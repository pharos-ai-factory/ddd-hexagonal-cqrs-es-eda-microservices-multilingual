package di

import (
	"crypto/tls"
	"crypto/x509"
	"fmt"
	"os"
	"slices"

	"github.com/pharos-ai-factory/ddd-hexagonal-cqrs-es-eda-microservices-multilingual/services/storefront/adaptors/messaging/querygrpc"
	"github.com/pharos-ai-factory/ddd-hexagonal-cqrs-es-eda-microservices-multilingual/services/storefront/apps/support"
	"github.com/pharos-ai-factory/ddd-hexagonal-cqrs-es-eda-microservices-multilingual/services/storefront/foundation/config"
)

func configureQueryTransport(service *support.StorefrontRuntime, menu menuRequests, ordering orderingRequests) error {
	address := os.Getenv("QUERY_GRPC_LISTEN_ADDR")
	if address == "" {
		return nil
	}
	ca, err := config.Secret("QUERY_GRPC_CA")
	if err != nil {
		return err
	}
	cert, err := config.Secret("QUERY_GRPC_CERT")
	if err != nil {
		return err
	}
	key, err := config.Secret("QUERY_GRPC_KEY")
	if err != nil {
		return err
	}
	roots := x509.NewCertPool()
	identity, err := tls.X509KeyPair([]byte(cert), []byte(key))
	if err != nil || !roots.AppendCertsFromPEM([]byte(ca)) {
		return fmt.Errorf("invalid query TLS credentials")
	}
	tlsConfig := &tls.Config{
		MinVersion:   tls.VersionTLS12,
		Certificates: []tls.Certificate{identity},
		ClientCAs:    roots,
		ClientAuth:   tls.RequireAndVerifyClientCert,
		VerifyConnection: func(state tls.ConnectionState) error {
			if len(state.PeerCertificates) == 0 || !slices.Contains(state.PeerCertificates[0].DNSNames, "cafe-api") {
				return fmt.Errorf("query caller certificate has no enrolled identity")
			}
			return nil
		},
	}
	server := querygrpc.New(tlsConfig, menu.RabbitMQRequestRegistry, ordering.RabbitMQRequestRegistry)
	service.ListenQueries = func() (func(), error) { return querygrpc.Listen(server, address) }
	return nil
}
