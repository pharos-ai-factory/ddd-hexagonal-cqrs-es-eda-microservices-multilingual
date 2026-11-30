package querygrpc

import (
	"context"
	"crypto/tls"
	"errors"
	"net"
	"slices"
	"testing"

	"github.com/pharos-ai-factory/ddd-hexagonal-cqrs-es-eda-microservices-multilingual/services/storefront/adaptors/messaging/querygrpc/generated"
	"github.com/pharos-ai-factory/ddd-hexagonal-cqrs-es-eda-microservices-multilingual/services/storefront/adaptors/messaging/requests"
	pb "github.com/pharos-ai-factory/ddd-hexagonal-cqrs-es-eda-microservices-multilingual/services/storefront/contracts/requests/generated/cafe/requests/v1"
	menu "github.com/pharos-ai-factory/ddd-hexagonal-cqrs-es-eda-microservices-multilingual/services/storefront/contracts/requests/generated/cafe/requests/v1/contexts/menu"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/metadata"
	"google.golang.org/grpc/status"
	"google.golang.org/protobuf/proto"
)

const requestID = "a8e1b05f-b6d7-43a8-9134-ed6ce13744cf"

func TestServerRegistersOnlyGeneratedOwnerReads(t *testing.T) {
	server := New(&tls.Config{MinVersion: tls.VersionTLS12}, requests.New("menu"), requests.New("ordering"))
	t.Cleanup(server.Stop)
	services := server.GetServiceInfo()
	want := map[string][]string{
		"cafe.menu.queries.v1.MenuQueries":         {"GetDrink", "GetEdition", "ListDrinks", "ListEditions"},
		"cafe.ordering.queries.v1.OrderingQueries": {"GetOrder", "ListOrders"},
	}
	if len(services) != len(want) {
		t.Fatalf("unexpected private gRPC services: %v", services)
	}
	for service, expected := range want {
		var names []string
		for _, method := range services[service].Methods {
			if method.IsClientStream || method.IsServerStream {
				t.Fatalf("unexpected stream for %s.%s", service, method.Name)
			}
			names = append(names, method.Name)
		}
		slices.Sort(names)
		if !slices.Equal(names, expected) {
			t.Fatalf("%s methods = %v, want %v", service, names, expected)
		}
	}
}

func TestDispatchMapsTypedOwnerReplies(t *testing.T) {
	method := generated.Method{Query: "getDrink", Response: "drink"}
	decode := func(message any) error {
		message.(*menu.GetDrink).Id = requestID
		return nil
	}
	ctx := metadata.NewIncomingContext(t.Context(), metadata.Pairs("x-request-id", requestID))
	for _, test := range []struct {
		name    string
		result  pb.Reply
		failure error
		code    codes.Code
		message string
	}{
		{"loaded", &menu.Reply{Payload: &menu.Reply_Drink{Drink: &menu.LoadedDrink{Exists: true, Version: 7}}}, nil, codes.OK, ""},
		{"missing", &menu.Reply{Payload: &menu.Reply_Error{Error: &pb.RequestError{Code: "not_found", Message: "missing drink"}}}, nil, codes.NotFound, "missing drink"},
		{"storage unavailable", nil, errors.New("private database detail"), codes.Unavailable, "temporarily_unavailable"},
		{"wrong response type", &menu.Reply{Payload: &menu.Reply_Drinks{Drinks: &menu.Drinks{}}}, nil, codes.Internal, "invalid query response binding"},
	} {
		t.Run(test.name, func(t *testing.T) {
			registry := requests.New("menu")
			calls := 0
			requests.Query(registry, pb.MenuQueryGetDrink, (*menu.GetDrink).GetId,
				func(_ context.Context, id string) (pb.Reply, error) {
					calls++
					if id != requestID {
						t.Fatalf("owner received %q, want fixture identity", id)
					}
					return test.result, test.failure
				}, func(_ string, result pb.Reply) (pb.Reply, error) { return result, nil })
			result, err := dispatch(ctx, registry, method, decode)
			if calls != 1 || status.Code(err) != test.code || status.Convert(err).Message() != test.message {
				t.Fatalf("query dispatched %d times, returned %v, %v", calls, result, err)
			}
			if test.code == codes.OK {
				if !proto.Equal(result, test.result.(*menu.Reply).GetDrink()) {
					t.Fatalf("query returned %v, want the typed owner result", result)
				}
			} else if result != nil {
				t.Fatalf("rejected query returned a payload: %v", result)
			}
		})
	}
}

func TestDispatchRejectsInvalidRequestAndBinding(t *testing.T) {
	const correlation = "x-request-id"
	valid := metadata.NewIncomingContext(t.Context(), metadata.Pairs(correlation, requestID))
	method := generated.Method{Query: "getDrink", Response: "drink"}
	decode := func(any) error { return errors.New("cannot decode") }
	registry := requests.New("menu")
	for _, test := range []struct {
		name     string
		ctx      context.Context
		registry *requests.RabbitMQRequestRegistry
		method   generated.Method
		decode   func(any) error
		code     codes.Code
	}{
		{"missing identity", t.Context(), registry, method, decode, codes.InvalidArgument},
		{"duplicate identity", metadata.NewIncomingContext(t.Context(), metadata.Pairs(correlation, requestID, correlation, requestID)), registry, method, decode, codes.InvalidArgument},
		{"invalid identity", metadata.NewIncomingContext(t.Context(), metadata.Pairs(correlation, "invalid")), registry, method, decode, codes.InvalidArgument},
		{"invalid owner configuration", valid, &requests.RabbitMQRequestRegistry{Owner: "unknown"}, method, decode, codes.Internal},
		{"invalid method configuration", valid, registry, generated.Method{Query: "unknown"}, decode, codes.Internal},
		{"invalid encoding", valid, registry, method, decode, codes.InvalidArgument},
		{"unregistered query", valid, registry, method, func(message any) error {
			message.(*menu.GetDrink).Id = requestID
			return nil
		}, codes.InvalidArgument},
	} {
		t.Run(test.name, func(t *testing.T) {
			result, err := dispatch(test.ctx, test.registry, test.method, test.decode)
			if result != nil || status.Code(err) != test.code {
				t.Fatalf("dispatch returned %v, %v, want %v", result, err, test.code)
			}
		})
	}
}

func TestListenAcquiresAndDrainsAQueryListener(t *testing.T) {
	reserved, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = reserved.Close() })
	server := New(&tls.Config{MinVersion: tls.VersionTLS12}, requests.New("menu"))
	t.Cleanup(server.Stop)
	if stop, err := Listen(server, reserved.Addr().String()); err == nil || stop != nil {
		t.Fatalf("expected an error for the reserved address, got %v", err)
	}
	stop, err := Listen(server, "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	stop()
}
