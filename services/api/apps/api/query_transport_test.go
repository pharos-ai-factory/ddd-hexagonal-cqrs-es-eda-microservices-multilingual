package main

import (
	"bytes"
	"context"
	"crypto/ed25519"
	"crypto/rand"
	"crypto/tls"
	"crypto/x509"
	"crypto/x509/pkix"
	"encoding/pem"
	"errors"
	"math/big"
	"net"
	"os"
	"strings"
	"testing"
	"time"

	"github.com/pharos-ai-factory/ddd-hexagonal-cqrs-es-eda-microservices-multilingual/services/api/adaptors/messaging"
	"github.com/pharos-ai-factory/ddd-hexagonal-cqrs-es-eda-microservices-multilingual/services/api/adaptors/messaging/querygrpc"
	"github.com/pharos-ai-factory/ddd-hexagonal-cqrs-es-eda-microservices-multilingual/services/api/apps/support"
	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/connectivity"
	"google.golang.org/grpc/credentials"
	"google.golang.org/grpc/health"
	healthpb "google.golang.org/grpc/health/grpc_health_v1"
	"google.golang.org/grpc/status"
)

func TestRequestTransportEnrolsConfiguredWorkloadsAndClosesChannels(t *testing.T) {
	clearQueryEnvironment(t)
	broker := &messaging.RabbitMQRequestClient{}
	scope := &support.ResourceScope{}
	t.Cleanup(scope.Close)
	client, err := requestTransport(scope, broker)
	if err != nil || client == nil || len(client.Owners) != 0 || client.Broker != broker {
		t.Fatalf("broker-only transport = %v, %v", client, err)
	}

	setQueryIdentity(t)
	t.Setenv("QUERY_GRPC_STOREFRONT_ADDR", "127.0.0.1:9090")
	t.Setenv("QUERY_GRPC_ENGAGEMENT_ADDR", "[::1]:9091")
	client, err = requestTransport(scope, broker)
	if err != nil {
		t.Fatal(err)
	}
	storefront, engagement := client.Owners["menu"], client.Owners["loyalty"]
	if len(client.Owners) != 4 || client.Broker != broker || storefront == nil || engagement == nil ||
		storefront == engagement || storefront != client.Owners["ordering"] || engagement != client.Owners["communication"] {
		t.Fatalf("unexpected owner channels: %v", client.Owners)
	}
	if storefront.Target() != "dns:///127.0.0.1:9090" || engagement.Target() != "dns:///[::1]:9091" {
		t.Fatalf("unexpected targets: %s, %s", storefront.Target(), engagement.Target())
	}

	scope.Close()
	if storefront.GetState() != connectivity.Shutdown || engagement.GetState() != connectivity.Shutdown {
		t.Fatal("resource scope did not close the private query channels")
	}
}

func TestRequestTransportRejectsInvalidAddressesBeforeLoadingCredentials(t *testing.T) {
	clearQueryEnvironment(t)
	for _, address := range []string{"127.0.0.1", ":9090", "127.0.0.1:0", "127.0.0.1:65536", "127.0.0.1 :9090"} {
		t.Run(address, func(t *testing.T) {
			t.Setenv("QUERY_GRPC_OPERATIONS_ADDR", address)
			client, err := requestTransport(&support.ResourceScope{}, nil)
			if client != nil || err == nil || err.Error() != "QUERY_GRPC_OPERATIONS_ADDR must be a host and port" {
				t.Fatalf("transport for %q = %v, %v", address, client, err)
			}
		})
	}
}

func TestQueryTLSRequiresACompleteValidIdentity(t *testing.T) {
	clearQueryEnvironment(t)
	t.Setenv("QUERY_GRPC_OPERATIONS_ADDR", "127.0.0.1:9090")
	client, err := requestTransport(&support.ResourceScope{}, nil)
	if client != nil || err == nil || !strings.Contains(err.Error(), "QUERY_GRPC_CA is required") {
		t.Fatalf("transport without a CA = %v, %v", client, err)
	}

	trusted, identityPEM := setQueryIdentity(t)
	for _, name := range []string{"QUERY_GRPC_CA", "QUERY_GRPC_CERT", "QUERY_GRPC_KEY"} {
		t.Run(name+" absent", func(t *testing.T) {
			t.Setenv(name, "")
			config, err := queryTLS()
			if config != nil || err == nil || !strings.Contains(err.Error(), name+" is required") {
				t.Fatalf("TLS with %s absent = %v, %v", name, config, err)
			}
		})
		t.Run(name+" invalid", func(t *testing.T) {
			t.Setenv(name, "invalid PEM")
			config, err := queryTLS()
			if config != nil || err == nil || err.Error() != "invalid query TLS credentials" {
				t.Fatalf("TLS with invalid %s = %v, %v", name, config, err)
			}
		})
	}
	config, err := queryTLS()
	if err != nil || config == nil || config.MinVersion != tls.VersionTLS12 || config.RootCAs == nil || len(config.Certificates) != 1 || config.InsecureSkipVerify {
		t.Fatalf("valid query credentials did not produce a verified client configuration: %v", err)
	}
	identity, _ := pem.Decode(identityPEM)
	certificates := config.Certificates[0].Certificate
	if len(certificates) != 1 || !bytes.Equal(certificates[0], identity.Bytes) || !config.RootCAs.Equal(trusted.roots()) {
		t.Fatal("TLS configuration did not use the fixture certificate and root")
	}
}

func TestDialAuthenticatesTheConfiguredWorkloadWithMutualTLS(t *testing.T) {
	clearQueryEnvironment(t)
	trusted, _ := setQueryIdentity(t)
	untrusted := newQueryAuthority(t, "untrusted query test CA")
	config, err := queryTLS()
	if err != nil {
		t.Fatal(err)
	}
	for _, test := range []struct {
		name      string
		workload  string
		identity  string
		authority queryTestAuthority
		wantError string
	}{
		{"storefront", "storefront", "storefront", trusted, ""},
		{"operations", "operations", "operations", trusted, ""},
		{"different workload", "storefront", "operations", trusted, "certificate is valid for operations, not storefront"},
		{"untrusted issuer", "storefront", "storefront", untrusted, "certificate signed by unknown authority"},
	} {
		t.Run(test.name, func(t *testing.T) {
			certificate, key := test.authority.issue(t, 3, test.identity, x509.ExtKeyUsageServerAuth)
			identity, err := tls.X509KeyPair(certificate, key)
			if err != nil {
				t.Fatal(err)
			}
			server := grpc.NewServer(grpc.Creds(credentials.NewTLS(&tls.Config{
				MinVersion: tls.VersionTLS12, Certificates: []tls.Certificate{identity},
				ClientAuth: tls.RequireAndVerifyClientCert, ClientCAs: trusted.roots(),
			})))
			healthpb.RegisterHealthServer(server, health.NewServer())
			listener, err := net.Listen("tcp", "127.0.0.1:0")
			if err != nil {
				t.Fatal(err)
			}
			serveDone := make(chan error, 1)
			go func() { serveDone <- server.Serve(listener) }()
			t.Cleanup(func() {
				server.Stop()
				if err := <-serveDone; err != nil && !errors.Is(err, grpc.ErrServerStopped) {
					t.Errorf("fixture gRPC server failed: %v", err)
				}
			})
			connection, err := querygrpc.Dial(listener.Addr().String(), test.workload, config)
			if err != nil {
				t.Fatal(err)
			}
			t.Cleanup(func() { _ = connection.Close() })
			ctx, cancel := context.WithTimeout(t.Context(), 5*time.Second)
			defer cancel()
			reply, err := healthpb.NewHealthClient(connection).Check(ctx, &healthpb.HealthCheckRequest{})
			if test.wantError != "" {
				if status.Code(err) != codes.Unavailable || !strings.Contains(status.Convert(err).Message(), test.wantError) {
					t.Fatalf("expected certificate validation failure %q, got %v", test.wantError, err)
				}
				return
			}
			if err != nil || reply.GetStatus() != healthpb.HealthCheckResponse_SERVING {
				t.Fatalf("mutual TLS health check returned %v, %v", reply, err)
			}
		})
	}
}

func clearQueryEnvironment(t *testing.T) {
	t.Helper()
	for _, name := range []string{"QUERY_GRPC_STOREFRONT_ADDR", "QUERY_GRPC_OPERATIONS_ADDR", "QUERY_GRPC_ENGAGEMENT_ADDR", "QUERY_GRPC_CA", "QUERY_GRPC_CERT", "QUERY_GRPC_KEY"} {
		t.Setenv(name, "")
		t.Setenv(name+"_FILE", "")
		if err := os.Unsetenv(name + "_FILE"); err != nil {
			t.Fatal(err)
		}
	}
}

func setQueryIdentity(t *testing.T) (queryTestAuthority, []byte) {
	t.Helper()
	authority := newQueryAuthority(t, "trusted query test CA")
	certificate, key := authority.issue(t, 2, "cafe-api", x509.ExtKeyUsageClientAuth)
	t.Setenv("QUERY_GRPC_CA", string(pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: authority.certificate.Raw})))
	t.Setenv("QUERY_GRPC_CERT", string(certificate))
	t.Setenv("QUERY_GRPC_KEY", string(key))
	return authority, certificate
}

type queryTestAuthority struct {
	certificate *x509.Certificate
	key         ed25519.PrivateKey
}

func newQueryAuthority(t *testing.T, name string) queryTestAuthority {
	t.Helper()
	public, private, err := ed25519.GenerateKey(rand.Reader)
	if err != nil {
		t.Fatal(err)
	}
	template := &x509.Certificate{
		SerialNumber: big.NewInt(1), Subject: pkix.Name{CommonName: name},
		NotBefore: time.Date(2000, 1, 1, 0, 0, 0, 0, time.UTC), NotAfter: time.Date(2100, 1, 1, 0, 0, 0, 0, time.UTC),
		IsCA: true, BasicConstraintsValid: true, KeyUsage: x509.KeyUsageCertSign,
	}
	der, err := x509.CreateCertificate(rand.Reader, template, template, public, private)
	if err != nil {
		t.Fatal(err)
	}
	certificate, err := x509.ParseCertificate(der)
	if err != nil {
		t.Fatal(err)
	}
	return queryTestAuthority{certificate, private}
}

func (a queryTestAuthority) roots() *x509.CertPool {
	roots := x509.NewCertPool()
	roots.AddCert(a.certificate)
	return roots
}

func (a queryTestAuthority) issue(t *testing.T, serial int64, name string, usage x509.ExtKeyUsage) ([]byte, []byte) {
	t.Helper()
	public, private, err := ed25519.GenerateKey(rand.Reader)
	if err != nil {
		t.Fatal(err)
	}
	template := &x509.Certificate{
		SerialNumber: big.NewInt(serial), DNSNames: []string{name},
		NotBefore: a.certificate.NotBefore, NotAfter: a.certificate.NotAfter,
		KeyUsage: x509.KeyUsageDigitalSignature, ExtKeyUsage: []x509.ExtKeyUsage{usage},
	}
	der, err := x509.CreateCertificate(rand.Reader, template, a.certificate, public, a.key)
	if err != nil {
		t.Fatal(err)
	}
	key, err := x509.MarshalPKCS8PrivateKey(private)
	if err != nil {
		t.Fatal(err)
	}
	return pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: der}), pem.EncodeToMemory(&pem.Block{Type: "PRIVATE KEY", Bytes: key})
}
