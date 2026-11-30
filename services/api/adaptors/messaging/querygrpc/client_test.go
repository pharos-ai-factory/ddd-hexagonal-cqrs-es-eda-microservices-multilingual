package querygrpc

import (
	"context"
	"crypto/tls"
	"errors"
	"net"
	"testing"
	"time"

	pb "github.com/pharos-ai-factory/ddd-hexagonal-cqrs-es-eda-microservices-multilingual/services/api/adaptors/messaging/generated/cafe/requests/v1"
	menu "github.com/pharos-ai-factory/ddd-hexagonal-cqrs-es-eda-microservices-multilingual/services/api/adaptors/messaging/generated/cafe/requests/v1/contexts/menu"
	ordering "github.com/pharos-ai-factory/ddd-hexagonal-cqrs-es-eda-microservices-multilingual/services/api/adaptors/messaging/generated/cafe/requests/v1/contexts/ordering"
	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/credentials/insecure"
	"google.golang.org/grpc/metadata"
	"google.golang.org/grpc/status"
	"google.golang.org/grpc/test/bufconn"
)

const id = "a8e1b05f-b6d7-43a8-9134-ed6ce13744cf"

type brokerStub struct{ calls int }

func (b *brokerStub) Call(context.Context, pb.Request) (pb.Reply, error) {
	b.calls++
	return nil, errors.New("broker called")
}

func TestQueryTransportKeepsOwnerResultAndFailsClosed(t *testing.T) {
	idCopy := id
	server := grpc.NewServer()
	server.RegisterService(&grpc.ServiceDesc{
		ServiceName: "cafe.menu.queries.v1.MenuQueries",
		Methods: []grpc.MethodDesc{
			{MethodName: "ListDrinks", Handler: func(_ any, ctx context.Context, decode func(any) error, _ grpc.UnaryServerInterceptor) (any, error) {
				var query menu.ListDrinks
				if err := decode(&query); err != nil {
					return nil, err
				}
				ids := metadata.ValueFromIncomingContext(ctx, "x-request-id")
				if len(ids) != 1 || ids[0] != id || query.GetPage().GetLimit() != 2 || query.GetPage().GetAfter() != id {
					return nil, status.Error(codes.InvalidArgument, "query lost request identity or pagination")
				}
				if _, ok := ctx.Deadline(); !ok {
					return nil, status.Error(codes.Internal, "query has no deadline")
				}
				return &menu.Drinks{Paged: true, NextId: &idCopy, Items: []*menu.LoadedDrink{{Exists: true, Version: 7}}}, nil
			}},
			{MethodName: "GetDrink", Handler: func(_ any, _ context.Context, decode func(any) error, _ grpc.UnaryServerInterceptor) (any, error) {
				var query menu.GetDrink
				if err := decode(&query); err != nil {
					return nil, err
				}
				if query.GetId() == "cd064b73-b139-4db4-a104-d1763f5ee9e0" {
					return nil, status.Error(codes.InvalidArgument, "owner validation detail")
				}
				return nil, status.Error(codes.NotFound, "missing drink")
			}},
		},
	}, nil)
	listener := bufconn.Listen(65536)
	go func() { _ = server.Serve(listener) }()
	defer server.Stop()
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	conn, err := grpc.NewClient("passthrough:///test", grpc.WithTransportCredentials(insecure.NewCredentials()),
		grpc.WithContextDialer(func(ctx context.Context, _ string) (net.Conn, error) { return listener.DialContext(ctx) }))
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = conn.Close() }()
	broker := &brokerStub{}
	client := &Client{Broker: broker, Owners: map[string]*grpc.ClientConn{"menu": conn}}
	from := id
	list := &menu.Request{ContractVersion: 1, RequestId: id, Context: "menu",
		Payload: &menu.Request_Query{Query: &menu.Query{Payload: &menu.Query_ListDrinks{
			ListDrinks: &menu.ListDrinks{Page: &pb.PageRequest{Limit: 2, After: &from}},
		}}},
	}
	result, err := client.Call(ctx, list)
	if err != nil {
		t.Fatal(err)
	}
	page := result.(*menu.Reply).GetDrinks()
	if page.GetNextId() != id || !page.GetPaged() || len(page.GetItems()) != 1 || page.GetItems()[0].GetVersion() != 7 || result.GetRequestId() != id {
		t.Fatalf("unexpected query reply: %v", result)
	}

	get := &menu.Request{ContractVersion: 1, RequestId: id, Context: "menu",
		Payload: &menu.Request_Query{Query: &menu.Query{Payload: &menu.Query_GetDrink{GetDrink: &menu.GetDrink{Id: id}}}},
	}
	result, err = client.Call(ctx, get)
	if err != nil || result.GetError().GetCode() != "not_found" || result.GetError().GetMessage() != "missing drink" {
		t.Fatalf("failed to preserve owner rejection: reply=%v error=%v", result, err)
	}

	get.GetQuery().GetGetDrink().Id = "cd064b73-b139-4db4-a104-d1763f5ee9e0"
	result, err = client.Call(ctx, get)
	if err != nil || result.GetError().GetCode() != "invalid_request" || result.GetError().GetMessage() != "" {
		t.Fatalf("failed to translate owner validation: reply=%v error=%v", result, err)
	}
	get.ContractVersion = 0
	if result, err := client.Call(ctx, get); err == nil || result != nil || broker.calls != 0 {
		t.Fatalf("invalid envelope escaped local validation: reply=%v error=%v broker calls=%d", result, err, broker.calls)
	}

	server.Stop()
	if _, err := client.Call(ctx, list); err == nil || broker.calls != 0 {
		t.Fatalf("enrolled read must fail on gRPC: broker calls=%d error=%v", broker.calls, err)
	}
	_, _ = client.Call(ctx, &menu.Request{Context: "menu", Payload: &menu.Request_Command{Command: &menu.Command{}}})
	_, _ = client.Call(ctx, &ordering.Request{Context: "ordering", Payload: &ordering.Request_Query{Query: &ordering.Query{}}})
	if broker.calls != 2 {
		t.Fatalf("the command and unenrolled read should use RabbitMQ, got %d calls", broker.calls)
	}
}

func TestDialKeepsWorkloadIdentityConfigurationIndependent(t *testing.T) {
	config := &tls.Config{MinVersion: tls.VersionTLS12, ServerName: "shared defaults"}
	for _, workload := range []string{"storefront", "operations"} {
		connection, err := Dial("127.0.0.1:9090", workload, config)
		if err != nil {
			t.Fatal(err)
		}
		t.Cleanup(func() { _ = connection.Close() })
		if config.ServerName != "shared defaults" || connection.Target() != "dns:///127.0.0.1:9090" {
			t.Fatalf("dial for %s altered shared TLS or selected the wrong resolver", workload)
		}
	}
}
