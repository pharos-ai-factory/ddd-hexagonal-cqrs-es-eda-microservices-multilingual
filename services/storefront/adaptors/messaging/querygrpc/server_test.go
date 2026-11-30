package querygrpc

import (
	"context"
	"crypto/tls"
	"errors"
	"net"
	"slices"
	"syscall"
	"testing"
	"time"

	"github.com/pharos-ai-factory/ddd-hexagonal-cqrs-es-eda-microservices-multilingual/services/storefront/adaptors/messaging/querygrpc/generated"
	"github.com/pharos-ai-factory/ddd-hexagonal-cqrs-es-eda-microservices-multilingual/services/storefront/adaptors/messaging/requests"
	pb "github.com/pharos-ai-factory/ddd-hexagonal-cqrs-es-eda-microservices-multilingual/services/storefront/contracts/requests/generated/cafe/requests/v1"
	menu "github.com/pharos-ai-factory/ddd-hexagonal-cqrs-es-eda-microservices-multilingual/services/storefront/contracts/requests/generated/cafe/requests/v1/contexts/menu"
	testsupport "github.com/pharos-ai-factory/ddd-hexagonal-cqrs-es-eda-microservices-multilingual/services/storefront/tests/support"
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
		decoded  bool
		code     codes.Code
		message  string
	}{
		{"missing identity", t.Context(), registry, method, nil, false, codes.InvalidArgument, "invalid_request"},
		{"duplicate identity", metadata.NewIncomingContext(t.Context(), metadata.Pairs(correlation, requestID, correlation, requestID)), registry, method, nil, false, codes.InvalidArgument, "invalid_request"},
		{"invalid identity", metadata.NewIncomingContext(t.Context(), metadata.Pairs(correlation, "invalid")), registry, method, nil, false, codes.InvalidArgument, "invalid_request"},
		{"invalid owner configuration", valid, &requests.RabbitMQRequestRegistry{Owner: "unknown"}, method, nil, false, codes.Internal, "invalid owner binding"},
		{"invalid method configuration", valid, registry, generated.Method{Query: "unknown"}, nil, false, codes.Internal, "invalid query input binding"},
		{"invalid encoding", valid, registry, method, decode, true, codes.InvalidArgument, "invalid_request"},
		{"unregistered query", valid, registry, method, func(message any) error {
			message.(*menu.GetDrink).Id = requestID
			return nil
		}, true, codes.InvalidArgument, "invalid_request"},
	} {
		t.Run(test.name, func(t *testing.T) {
			calls := 0
			result, err := dispatch(test.ctx, test.registry, test.method, func(message any) error {
				calls++
				if test.decode == nil {
					t.Error("decoded before validating the request identity and binding")
					return nil
				}
				return test.decode(message)
			})
			if result != nil || status.Code(err) != test.code || status.Convert(err).Message() != test.message {
				t.Fatalf("dispatch returned %v, %v, want %v (%s)", result, err, test.code, test.message)
			}
			if (test.decoded && calls != 1) || (!test.decoded && calls != 0) {
				t.Fatalf("unexpected decoder calls: %d", calls)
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
	if stop, err := Listen(server, reserved.Addr().String()); !errors.Is(err, syscall.EADDRINUSE) || stop != nil {
		t.Fatalf("expected address-in-use for the reserved listener, got %v", err)
	}
	address, stop := testsupport.ListenOnLoopback(t, func(address string) (func(), error) { return Listen(server, address) })
	connection, err := net.DialTimeout("tcp", address, time.Second)
	if err != nil {
		t.Fatalf("query listener did not accept a connection: %v", err)
	}
	if err := connection.Close(); err != nil {
		t.Fatal(err)
	}

	stop()
	rebound, err := net.Listen("tcp", address)
	if err != nil {
		t.Fatalf("query listener did not release its address on drain: %v", err)
	}
	t.Cleanup(func() { _ = rebound.Close() })
}
