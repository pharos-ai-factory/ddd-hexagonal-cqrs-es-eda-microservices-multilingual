// Package querygrpc serves the typed owner query methods on a private listener.
package querygrpc

import (
	"context"
	"crypto/tls"
	"fmt"
	"log/slog"
	"net"
	"strings"
	"time"

	"github.com/pharos-ai-factory/ddd-hexagonal-cqrs-es-eda-microservices-multilingual/services/storefront/adaptors/messaging/querygrpc/generated"
	"github.com/pharos-ai-factory/ddd-hexagonal-cqrs-es-eda-microservices-multilingual/services/storefront/adaptors/messaging/requests"
	pb "github.com/pharos-ai-factory/ddd-hexagonal-cqrs-es-eda-microservices-multilingual/services/storefront/contracts/requests/generated/cafe/requests/v1"
	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/credentials"
	"google.golang.org/grpc/metadata"
	"google.golang.org/grpc/status"
	"google.golang.org/protobuf/proto"
)

func New(config *tls.Config, registries ...*requests.RabbitMQRequestRegistry) *grpc.Server {
	server := grpc.NewServer(grpc.Creds(credentials.NewTLS(config)), grpc.MaxRecvMsgSize(65536),
		grpc.WaitForHandlers(true))
	for _, registry := range registries {
		var service grpc.ServiceDesc
		for _, method := range generated.Methods[registry.Owner] {
			serviceName, methodName, _ := strings.Cut(method.Path[1:], "/")
			service.ServiceName = serviceName
			service.Methods = append(service.Methods, grpc.MethodDesc{
				MethodName: methodName,
				Handler: func(_ any, ctx context.Context, decode func(any) error, _ grpc.UnaryServerInterceptor) (any, error) {
					return dispatch(ctx, registry, method, decode)
				},
			})
		}
		server.RegisterService(&service, nil)
	}
	return server
}

func dispatch(ctx context.Context, registry *requests.RabbitMQRequestRegistry, method generated.Method, decode func(any) error) (proto.Message, error) {
	ids := metadata.ValueFromIncomingContext(ctx, "x-request-id")
	if len(ids) != 1 || !requests.ValidID(ids[0]) {
		return nil, status.Error(codes.InvalidArgument, "invalid_request")
	}
	request, err := pb.NewRequest(registry.Owner, ids[0])
	if err != nil {
		return nil, status.Error(codes.Internal, "invalid owner binding")
	}
	query, err := requests.NewPayload(request, "query")
	if err != nil {
		return nil, status.Error(codes.Internal, "invalid query binding")
	}
	input, err := requests.NewPayload(query, method.Query)
	if err != nil {
		return nil, status.Error(codes.Internal, "invalid query input binding")
	}
	if err := decode(input); err != nil {
		return nil, status.Error(codes.InvalidArgument, "invalid_request")
	}
	if requests.SetPayload(query, method.Query, input) != nil || requests.SetPayload(request, "query", query) != nil {
		return nil, status.Error(codes.Internal, "invalid query envelope binding")
	}

	reply := registry.Handle(ctx, request)
	if rejected := reply.GetError(); rejected != nil {
		switch rejected.Code {
		case "not_found":
			return nil, status.Error(codes.NotFound, rejected.Message)
		case "invalid_request":
			return nil, status.Error(codes.InvalidArgument, rejected.Code)
		default:
			return nil, status.Error(codes.Unavailable, "temporarily_unavailable")
		}
	}
	field, result, err := requests.Payload(reply)
	if err != nil || field.JSONName() != method.Response {
		return nil, status.Error(codes.Internal, "invalid query response binding")
	}
	return result, nil
}

// Listen acquires the port before the runtime starts its workers and returns its drain function.
func Listen(server *grpc.Server, address string) (func(), error) {
	listener, err := net.Listen("tcp", address)
	if err != nil {
		return nil, fmt.Errorf("query gRPC listener: %w", err)
	}
	go func() {
		if err := server.Serve(listener); err != nil && err != grpc.ErrServerStopped {
			slog.Error("query gRPC listener stopped", "error", err)
		}
	}()
	return func() {
		drained := make(chan struct{})
		go func() {
			server.GracefulStop()
			close(drained)
		}()
		timer := time.NewTimer(12 * time.Second)
		defer timer.Stop()
		select {
		case <-drained:
		case <-timer.C:
			server.Stop()
			<-drained
		}
	}, nil
}
