package di

import (
	"context"
	"crypto/ed25519"
	"crypto/rand"
	"crypto/tls"
	"crypto/x509"
	"crypto/x509/pkix"
	"encoding/pem"
	"math/big"
	"net"
	"os"
	"strings"
	"testing"
	"time"

	"github.com/pharos-ai-factory/ddd-hexagonal-cqrs-es-eda-microservices-multilingual/services/storefront/adaptors/messaging/requests"
	"github.com/pharos-ai-factory/ddd-hexagonal-cqrs-es-eda-microservices-multilingual/services/storefront/apps/support"
	q "github.com/pharos-ai-factory/ddd-hexagonal-cqrs-es-eda-microservices-multilingual/services/storefront/contexts/menu/application/queries"
	menu "github.com/pharos-ai-factory/ddd-hexagonal-cqrs-es-eda-microservices-multilingual/services/storefront/contracts/requests/generated/cafe/requests/v1/contexts/menu"
	testsupport "github.com/pharos-ai-factory/ddd-hexagonal-cqrs-es-eda-microservices-multilingual/services/storefront/tests/support"
	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/credentials"
	"google.golang.org/grpc/metadata"
	"google.golang.org/grpc/status"
)

func TestQueryTransportRequiresListenerCredentials(t *testing.T) {
	clearQueryEnvironment(t)
	service := &support.StorefrontRuntime{}
	if err := configureQueryTransport(service, menuRequests{}, orderingRequests{}); err != nil || service.ListenQueries != nil {
		t.Fatalf("disabled query listener returned %v", err)
	}

	t.Setenv("QUERY_GRPC_LISTEN_ADDR", "127.0.0.1:0")
	for _, name := range []string{"QUERY_GRPC_CA", "QUERY_GRPC_CERT", "QUERY_GRPC_KEY"} {
		if err := configureQueryTransport(service, menuRequests{}, orderingRequests{}); err == nil || !strings.Contains(err.Error(), name+" is required") {
			t.Fatalf("listener without %s returned %v", name, err)
		}
		t.Setenv(name, "not a PEM document")
	}
	if err := configureQueryTransport(service, menuRequests{}, orderingRequests{}); err == nil || err.Error() != "invalid query TLS credentials" {
		t.Fatalf("listener with malformed credentials returned %v", err)
	}
	if service.ListenQueries != nil {
		t.Fatal("invalid settings installed a query listener")
	}
}

func TestQueryTransportAdmitsOnlyTheEnrolledMutualTLSIdentity(t *testing.T) {
	clearQueryEnvironment(t)
	ca, signer, caPEM := queryAuthority(t)
	serverPEM, serverKey := queryCertificate(t, 2, "storefront", x509.ExtKeyUsageServerAuth, ca, signer)
	t.Setenv("QUERY_GRPC_CA", string(caPEM))
	t.Setenv("QUERY_GRPC_CERT", string(serverPEM))
	t.Setenv("QUERY_GRPC_KEY", string(serverKey))

	reserved, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	address := reserved.Addr().String()
	if err := reserved.Close(); err != nil {
		t.Fatal(err)
	}
	t.Setenv("QUERY_GRPC_LISTEN_ADDR", address)
	service := &support.StorefrontRuntime{}
	registry := menuRequestsProvider(nil, nil, nil, q.GetDrinkQueryHandler{ReadRepository: &queryReader{}}, q.ListDrinksQueryHandler{}, q.GetEditionQueryHandler{}, q.ListEditionsQueryHandler{})
	if err := configureQueryTransport(service, registry, orderingRequests{RabbitMQRequestRegistry: requests.New("ordering")}); err != nil {
		t.Fatal(err)
	}
	stop, err := service.ListenQueries()
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(stop)

	roots := x509.NewCertPool()
	if !roots.AppendCertsFromPEM(caPEM) {
		t.Fatal("could not load the fixture CA")
	}
	for _, test := range []struct {
		name   string
		serial int64
		code   codes.Code
	}{
		{"cafe-api", 3, codes.OK},
		{"other-workload", 4, codes.Unavailable},
		{"no-client-certificate", 0, codes.Unavailable},
	} {
		t.Run(test.name, func(t *testing.T) {
			config := &tls.Config{MinVersion: tls.VersionTLS12, RootCAs: roots, ServerName: "storefront"}
			if test.serial != 0 {
				cert, key := queryCertificate(t, test.serial, test.name, x509.ExtKeyUsageClientAuth, ca, signer)
				identity, err := tls.X509KeyPair(cert, key)
				if err != nil {
					t.Fatal(err)
				}
				config.Certificates = []tls.Certificate{identity}
			}
			connection, err := grpc.NewClient("passthrough:///"+address, grpc.WithTransportCredentials(credentials.NewTLS(config)))
			if err != nil {
				t.Fatal(err)
			}
			t.Cleanup(func() { _ = connection.Close() })
			ctx, cancel := context.WithTimeout(t.Context(), 5*time.Second)
			defer cancel()
			ctx = metadata.AppendToOutgoingContext(ctx, "x-request-id", "dcb0788c-e6bc-4d6e-86d4-fa4852c38aa1")
			result := new(menu.LoadedDrink)
			err = connection.Invoke(ctx, "/cafe.menu.queries.v1.MenuQueries/GetDrink", &menu.GetDrink{Id: testsupport.Drink}, result)
			if status.Code(err) != test.code {
				t.Fatalf("query status = %v, want %v", err, test.code)
			}
			if test.code == codes.OK && (!result.GetExists() || result.GetVersion() != 7) {
				t.Fatalf("authenticated query returned %v", result)
			}
		})
	}
}

func clearQueryEnvironment(t *testing.T) {
	t.Helper()
	for _, name := range []string{"QUERY_GRPC_LISTEN_ADDR", "QUERY_GRPC_CA", "QUERY_GRPC_CERT", "QUERY_GRPC_KEY"} {
		t.Setenv(name, "")
		t.Setenv(name+"_FILE", "")
		if err := os.Unsetenv(name + "_FILE"); err != nil {
			t.Fatal(err)
		}
	}
}

func queryAuthority(t *testing.T) (*x509.Certificate, ed25519.PrivateKey, []byte) {
	t.Helper()
	public, private, err := ed25519.GenerateKey(rand.Reader)
	if err != nil {
		t.Fatal(err)
	}
	template := &x509.Certificate{
		SerialNumber: big.NewInt(1), Subject: pkix.Name{CommonName: "query test CA"},
		NotBefore: time.Date(2000, 1, 1, 0, 0, 0, 0, time.UTC), NotAfter: time.Date(2100, 1, 1, 0, 0, 0, 0, time.UTC),
		IsCA: true, BasicConstraintsValid: true, KeyUsage: x509.KeyUsageCertSign,
	}
	der, err := x509.CreateCertificate(rand.Reader, template, template, public, private)
	if err != nil {
		t.Fatal(err)
	}
	authority, err := x509.ParseCertificate(der)
	if err != nil {
		t.Fatal(err)
	}
	return authority, private, pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: der})
}

func queryCertificate(t *testing.T, serial int64, name string, usage x509.ExtKeyUsage, authority *x509.Certificate, signer ed25519.PrivateKey) ([]byte, []byte) {
	t.Helper()
	public, private, err := ed25519.GenerateKey(rand.Reader)
	if err != nil {
		t.Fatal(err)
	}
	template := &x509.Certificate{
		SerialNumber: big.NewInt(serial), DNSNames: []string{name},
		NotBefore: authority.NotBefore, NotAfter: authority.NotAfter,
		KeyUsage: x509.KeyUsageDigitalSignature, ExtKeyUsage: []x509.ExtKeyUsage{usage},
	}
	der, err := x509.CreateCertificate(rand.Reader, template, authority, public, signer)
	if err != nil {
		t.Fatal(err)
	}
	key, err := x509.MarshalPKCS8PrivateKey(private)
	if err != nil {
		t.Fatal(err)
	}
	return pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: der}), pem.EncodeToMemory(&pem.Block{Type: "PRIVATE KEY", Bytes: key})
}
