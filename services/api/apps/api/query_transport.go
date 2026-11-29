package main

import (
	"crypto/tls"
	"crypto/x509"
	"fmt"
	"net"
	"os"
	"strconv"
	"strings"

	runtimeconfig "github.com/pharos-ai-factory/ddd-hexagonal-cqrs-es-eda-microservices-multilingual/services/api/adaptors/config"
	"github.com/pharos-ai-factory/ddd-hexagonal-cqrs-es-eda-microservices-multilingual/services/api/adaptors/messaging"
	"github.com/pharos-ai-factory/ddd-hexagonal-cqrs-es-eda-microservices-multilingual/services/api/adaptors/messaging/querygrpc"
	"github.com/pharos-ai-factory/ddd-hexagonal-cqrs-es-eda-microservices-multilingual/services/api/apps/support"
	"google.golang.org/grpc"
)

func requestTransport(scope *support.ResourceScope, broker *messaging.RabbitMQRequestClient) (*querygrpc.Client, error) {
	client := &querygrpc.Client{Broker: broker, Owners: make(map[string]*grpc.ClientConn)}
	workloads := []struct {
		name   string
		owners []string
	}{
		{"storefront", []string{"menu", "ordering"}},
		{"operations", []string{"preparation", "collection"}},
		{"engagement", []string{"loyalty", "communication"}},
	}
	var config *tls.Config
	for _, workload := range workloads {
		name := "QUERY_GRPC_" + strings.ToUpper(workload.name) + "_ADDR"
		address := os.Getenv(name)
		if address == "" {
			continue
		}
		host, port, splitErr := net.SplitHostPort(address)
		portNumber, portErr := strconv.ParseUint(port, 10, 16)
		if splitErr != nil || host == "" || portErr != nil || portNumber == 0 || strings.ContainsAny(address, "/ \t\r\n") {
			return nil, fmt.Errorf("%s must be a host and port", name)
		}
		if config == nil {
			var err error
			config, err = queryTLS()
			if err != nil {
				return nil, err
			}
		}
		conn, err := querygrpc.Dial(address, workload.name, config)
		if err != nil {
			return nil, fmt.Errorf("cannot configure %s gRPC channel: %w", workload.name, err)
		}
		scope.Add(func() { _ = conn.Close() })
		for _, owner := range workload.owners {
			client.Owners[owner] = conn
		}
	}
	return client, nil
}

func queryTLS() (*tls.Config, error) {
	ca, err := runtimeconfig.Secret("QUERY_GRPC_CA")
	if err != nil {
		return nil, err
	}
	cert, err := runtimeconfig.Secret("QUERY_GRPC_CERT")
	if err != nil {
		return nil, err
	}
	key, err := runtimeconfig.Secret("QUERY_GRPC_KEY")
	if err != nil {
		return nil, err
	}
	roots := x509.NewCertPool()
	pair, err := tls.X509KeyPair([]byte(cert), []byte(key))
	if err != nil || !roots.AppendCertsFromPEM([]byte(ca)) {
		return nil, fmt.Errorf("invalid query TLS credentials")
	}
	return &tls.Config{MinVersion: tls.VersionTLS12, RootCAs: roots, Certificates: []tls.Certificate{pair}}, nil
}
