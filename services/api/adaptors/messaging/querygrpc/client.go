// Package querygrpc routes enrolled owner reads over private gRPC.
package querygrpc

import (
	"context"
	"crypto/tls"
	"fmt"

	"github.com/pharos-ai-factory/ddd-hexagonal-cqrs-es-eda-microservices-multilingual/services/api/adaptors/messaging"
	pb "github.com/pharos-ai-factory/ddd-hexagonal-cqrs-es-eda-microservices-multilingual/services/api/adaptors/messaging/generated/cafe/requests/v1"
	"github.com/pharos-ai-factory/ddd-hexagonal-cqrs-es-eda-microservices-multilingual/services/api/adaptors/messaging/querygrpc/generated"
	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/credentials"
	"google.golang.org/grpc/metadata"
	"google.golang.org/grpc/status"
)

type RequestClient interface {
	Call(context.Context, pb.Request) (pb.Reply, error)
}

type Client struct {
	Broker RequestClient
	Owners map[string]*grpc.ClientConn
}

// Dial creates a reusable channel that verifies the configured workload's DNS identity.
func Dial(address, serverName string, config *tls.Config) (*grpc.ClientConn, error) {
	identity := config.Clone()
	identity.ServerName = serverName
	return grpc.NewClient("dns:///"+address, grpc.WithTransportCredentials(credentials.NewTLS(identity)),
		grpc.WithNoProxy(), grpc.WithDisableRetry(), grpc.WithDefaultServiceConfig(`{"loadBalancingConfig":[{"round_robin":{}}]}`),
		grpc.WithDefaultCallOptions(grpc.MaxCallRecvMsgSize(64<<20)))
}

func (c *Client) Call(ctx context.Context, request pb.Request) (pb.Reply, error) {
	conn := c.Owners[request.GetContext()]
	query := pb.Query(request)
	if conn == nil || query == nil {
		return c.Broker.Call(ctx, request)
	}
	name, input, err := messaging.Validate(request, request.GetContext())
	if err != nil {
		return nil, err
	}
	for _, method := range generated.Methods[request.GetContext()] {
		if method.Query != name {
			continue
		}
		reply, err := pb.NewReply(request.GetContext(), request.GetRequestId())
		if err != nil {
			return nil, err
		}
		output, err := messaging.NewPayload(reply, method.Response)
		if err != nil {
			return nil, err
		}
		call := metadata.NewOutgoingContext(ctx, metadata.Pairs("x-request-id", request.GetRequestId()))
		if err := conn.Invoke(call, method.Path, input, output); err != nil {
			return ownerError(reply, err)
		}
		return reply, messaging.SetPayload(reply, method.Response, output)
	}
	return nil, fmt.Errorf("no gRPC binding for %s.%s", request.GetContext(), name)
}

func ownerError(reply pb.Reply, err error) (pb.Reply, error) {
	var rejection pb.RequestError
	switch status.Code(err) {
	case codes.NotFound:
		rejection.Code, rejection.Message = "not_found", status.Convert(err).Message()
	case codes.InvalidArgument:
		// Older owner validators expose a single invalid-request code.
		rejection.Code = "invalid_request"
	default:
		return nil, err
	}
	return reply, messaging.SetPayload(reply, "error", &rejection)
}
