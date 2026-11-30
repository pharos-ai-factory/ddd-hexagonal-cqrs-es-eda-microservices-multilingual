package main

import (
	"crypto/ed25519"
	"crypto/rand"
	"crypto/tls"
	"crypto/x509"
	"encoding/pem"
	"math/big"
	"os"
	"strings"
	"testing"
	"time"

	"github.com/pharos-ai-factory/ddd-hexagonal-cqrs-es-eda-microservices-multilingual/services/api/adaptors/messaging"
	"github.com/pharos-ai-factory/ddd-hexagonal-cqrs-es-eda-microservices-multilingual/services/api/apps/support"
	"google.golang.org/grpc/connectivity"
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

	setQueryIdentity(t)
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
	if err != nil || config.MinVersion != tls.VersionTLS12 || config.RootCAs == nil || len(config.Certificates) != 1 || config.InsecureSkipVerify {
		t.Fatalf("valid query credentials did not produce a verified client configuration: %v", err)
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

func setQueryIdentity(t *testing.T) {
	t.Helper()
	public, private, err := ed25519.GenerateKey(rand.Reader)
	if err != nil {
		t.Fatal(err)
	}
	template := &x509.Certificate{
		SerialNumber: big.NewInt(1), IsCA: true, BasicConstraintsValid: true,
		NotBefore: time.Date(2000, 1, 1, 0, 0, 0, 0, time.UTC), NotAfter: time.Date(2100, 1, 1, 0, 0, 0, 0, time.UTC),
	}
	certificate, err := x509.CreateCertificate(rand.Reader, template, template, public, private)
	if err != nil {
		t.Fatal(err)
	}
	key, err := x509.MarshalPKCS8PrivateKey(private)
	if err != nil {
		t.Fatal(err)
	}
	certificatePEM := string(pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: certificate}))
	t.Setenv("QUERY_GRPC_CA", certificatePEM)
	t.Setenv("QUERY_GRPC_CERT", certificatePEM)
	t.Setenv("QUERY_GRPC_KEY", string(pem.EncodeToMemory(&pem.Block{Type: "PRIVATE KEY", Bytes: key})))
}
