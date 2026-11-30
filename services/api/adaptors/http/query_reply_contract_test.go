package http

import (
	"context"
	"encoding/base64"
	"encoding/json"
	"errors"
	"maps"
	"net/http"
	"net/http/httptest"
	"slices"
	"strings"
	"testing"

	"github.com/getkin/kin-openapi/openapi3"
	rpc "github.com/pharos-ai-factory/ddd-hexagonal-cqrs-es-eda-microservices-multilingual/services/api/adaptors/messaging"
	pb "github.com/pharos-ai-factory/ddd-hexagonal-cqrs-es-eda-microservices-multilingual/services/api/adaptors/messaging/generated/cafe/requests/v1"
	bindings "github.com/pharos-ai-factory/ddd-hexagonal-cqrs-es-eda-microservices-multilingual/services/api/adaptors/messaging/querygrpc/generated"
	contract "github.com/pharos-ai-factory/ddd-hexagonal-cqrs-es-eda-microservices-multilingual/services/api/adaptors/openapi"
	check "github.com/pharos-ai-factory/ddd-hexagonal-cqrs-es-eda-microservices-multilingual/services/api/tests/httpcontract"
)

func TestPublishedQueriesRejectMismatchedOwnerReplies(t *testing.T) {
	document := contract.Document("api")
	for _, query := range publishedQueries(t, document) {
		path, owner, operation := query.path, query.owner, query.operation
		name, list := queryPayloadName(operation.OperationID)
		var incomplete, mismatched any
		if list {
			incomplete = map[string]any{"items": []any{map[string]any{"exists": true, "version": 1}}}
			mismatched = map[string]any{"items": []any{}, "paged": true}
		} else {
			incomplete = map[string]any{"exists": true, "version": 1}
			example := operation.Responses.Value("200").Value.Content["application/json"].Example.(map[string]any)
			mismatched = queryFixtureWithID(example, "22222222-2222-4222-8222-222222222222")
		}
		for _, scenario := range []struct {
			label, payload string
			body           any
		}{
			{"command reply", "outcome", map[string]any{"aggregateId": contractID}},
			{"missing state", name, incomplete},
			{"mismatched identity or pagination", name, mismatched},
		} {
			t.Run(operation.OperationID+"/"+scenario.label, func(t *testing.T) {
				c := config()
				c.Owners = []string{owner}
				calls := 0
				c.Requests = requestCaller(func(_ context.Context, request pb.Request) (pb.Reply, error) {
					calls++
					operationID, query, err := rpc.Validate(request, owner)
					if err != nil || operationID != operation.OperationID {
						t.Fatalf("expected %s query, got %s (%v)", operation.OperationID, operationID, err)
					}
					if list {
						complete, ok := query.(interface{ GetPage() *pb.PageRequest })
						if !ok || complete.GetPage() != nil {
							t.Fatalf("expected complete list request, got %v", query)
						}
					} else {
						get, ok := query.(interface{ GetId() string })
						if !ok || get.GetId() != contractID {
							t.Fatalf("expected resource %s, got query %v", contractID, query)
						}
					}
					reply, err := pb.NewReply(owner, request.GetRequestId())
					if err != nil {
						t.Fatal(err)
					}
					setQueryReplyFixture(t, reply, scenario.payload, scenario.body)
					return reply, nil
				})
				r := httptest.NewRequest(http.MethodGet, strings.ReplaceAll(path, "{id}", contractID), nil)
				r.Header.Set("Authorization", "Bearer cli")
				response := httptest.NewRecorder()
				c.Handler().ServeHTTP(response, r)
				if calls != 1 || response.Code != http.StatusServiceUnavailable {
					t.Fatalf("request calls = %d, status = %d, reply = %s", calls, response.Code, response.Body.String())
				}
				var body struct{ Code string }
				if err := json.Unmarshal(response.Body.Bytes(), &body); err != nil || body.Code != "temporarily_unavailable" {
					t.Fatalf("invalid owner reply escaped HTTP error mapping: %s (%v)", response.Body.String(), err)
				}
				check.Response(t, document, r, response.Result())
			})
		}
	}
}

func TestPublishedListsPreserveResourceScopedCursors(t *testing.T) {
	document := contract.Document("api")
	const nextID = "22222222-2222-4222-8222-222222222222"
	const itemID = "33333333-3333-4333-8333-333333333333"
	var lists []publishedQuery
	for _, query := range publishedQueries(t, document) {
		if strings.HasPrefix(query.operation.OperationID, "list") {
			lists = append(lists, query)
		}
	}
	if len(lists) < 2 {
		t.Fatalf("need two published list resources to test cursor scope, got %d", len(lists))
	}
	for i, query := range lists {
		path, owner, operation := query.path, query.owner, query.operation
		t.Run(operation.OperationID, func(t *testing.T) {
			resource := strings.TrimPrefix(path, "/api")
			cursor := base64.RawURLEncoding.EncodeToString([]byte("1|" + resource + "|" + contractID))
			nextCursor := base64.RawURLEncoding.EncodeToString([]byte("1|" + resource + "|" + nextID))
			name, _ := queryPayloadName(operation.OperationID)
			itemRoute := document.Paths.Find(path + "/{id}")
			if itemRoute == nil || itemRoute.Get == nil {
				t.Fatalf("no item read contract for %s", path)
			}
			example := itemRoute.Get.Responses.Value("200").Value.Content["application/json"].Example.(map[string]any)
			loaded := queryFixtureWithID(example, itemID)
			c := config()
			c.Owners = []string{owner}
			calls := 0
			c.Requests = requestCaller(func(_ context.Context, request pb.Request) (pb.Reply, error) {
				calls++
				operationID, query, err := rpc.Validate(request, owner)
				if err != nil || operationID != operation.OperationID {
					t.Fatalf("expected %s query, got %s (%v)", operation.OperationID, operationID, err)
				}
				paged, ok := query.(interface{ GetPage() *pb.PageRequest })
				if !ok || paged.GetPage().GetLimit() != 1 || paged.GetPage().GetAfter() != contractID {
					t.Fatalf("query did not preserve the requested page: %v", query)
				}
				reply, err := pb.NewReply(owner, request.GetRequestId())
				if err != nil {
					t.Fatal(err)
				}
				setQueryReplyFixture(t, reply, name, map[string]any{"items": []any{loaded}, "paged": true, "nextId": nextID})
				return reply, nil
			})
			handler := c.Handler()
			invalidConfig := c
			invalidConfig.Requests = requestCaller(func(context.Context, pb.Request) (pb.Reply, error) {
				calls++
				return nil, errors.New("invalid cursor reached the owner")
			})
			invalidHandler := invalidConfig.Handler()
			otherResource := strings.TrimPrefix(lists[(i+1)%len(lists)].path, "/api")
			for _, invalid := range []struct{ label, value string }{
				{"different resource", "1|" + otherResource + "|" + contractID},
				{"unsupported version", "2|" + resource + "|" + contractID},
			} {
				t.Run(invalid.label, func(t *testing.T) {
					badCursor := base64.RawURLEncoding.EncodeToString([]byte(invalid.value))
					r := httptest.NewRequest(http.MethodGet, path+"?limit=1&cursor="+badCursor, nil)
					r.Header.Set("Authorization", "Bearer cli")
					response := httptest.NewRecorder()
					invalidHandler.ServeHTTP(response, r)
					var body struct{ Code string }
					if err := json.Unmarshal(response.Body.Bytes(), &body); err != nil ||
						response.Code != http.StatusBadRequest || body.Code != "invalid_pagination" || calls != 0 {
						t.Fatalf("invalid cursor reached %d owner requests and returned %d %s (%v)", calls, response.Code, response.Body.String(), err)
					}
					check.Response(t, document, r, response.Result())
				})
			}
			r := httptest.NewRequest(http.MethodGet, path+"?limit=1&cursor="+cursor, nil)
			r.Header.Set("Authorization", "Bearer cli")
			response := httptest.NewRecorder()
			handler.ServeHTTP(response, r)
			var body struct {
				Items []struct {
					State struct{ ID string }
				} `json:"items"`
				NextCursor string `json:"nextCursor"`
			}
			if err := json.Unmarshal(response.Body.Bytes(), &body); err != nil || response.Code != http.StatusOK || calls != 1 || len(body.Items) != 1 || body.Items[0].State.ID != itemID || body.NextCursor != nextCursor {
				t.Fatalf("list did not preserve the returned page: %d %s (%v)", response.Code, response.Body.String(), err)
			}
			check.Response(t, document, r, response.Result())
		})
	}
}

type publishedQuery struct {
	path, owner string
	operation   *openapi3.Operation
}

func publishedQueries(t *testing.T, document *openapi3.T) []publishedQuery {
	t.Helper()
	expected := map[string]string{}
	for owner, methods := range bindings.Methods {
		for _, method := range methods {
			if previous, duplicate := expected[method.Query]; duplicate {
				t.Fatalf("owner query %s appears in gRPC bindings for %s and %s", method.Query, previous, owner)
			}
			expected[method.Query] = owner
		}
	}
	if len(expected) == 0 {
		t.Fatal("generated gRPC bindings contain no owner queries")
	}

	paths := document.Paths.Map()
	queries := make([]publishedQuery, 0, len(expected))
	remaining := maps.Clone(expected)
	for _, path := range slices.Sorted(maps.Keys(paths)) {
		item := paths[path]
		if item.Get == nil {
			continue
		}
		name := item.Get.OperationID
		owner, known := expected[name]
		extension, tagged := item.Extensions["x-owner"]
		if !known && !tagged {
			continue
		}
		if !known {
			t.Fatalf("owned OpenAPI GET %s at %s has no generated gRPC binding", name, path)
		}
		if _, unseen := remaining[name]; !unseen {
			t.Fatalf("OpenAPI GET %s at %s duplicates an owner query", name, path)
		}
		if actual, ok := extension.(string); !ok || actual != owner {
			t.Fatalf("OpenAPI GET %s at %s has owner %v, want %s", name, path, extension, owner)
		}
		queries = append(queries, publishedQuery{path: path, owner: owner, operation: item.Get})
		delete(remaining, name)
	}
	if len(remaining) != 0 {
		t.Fatalf("published gRPC queries are missing from OpenAPI: %v", slices.Sorted(maps.Keys(remaining)))
	}
	return queries
}

func queryPayloadName(operation string) (string, bool) {
	name, list := strings.CutPrefix(operation, "list")
	if !list {
		name = strings.TrimPrefix(operation, "get")
	}
	return strings.ToLower(name[:1]) + name[1:], list
}

func queryFixtureWithID(example map[string]any, id string) map[string]any {
	loaded := maps.Clone(example)
	state := maps.Clone(example["state"].(map[string]any))
	state["id"] = id
	loaded["state"] = state
	return loaded
}

func setQueryReplyFixture(t *testing.T, reply pb.Reply, field string, body any) {
	t.Helper()
	payload, err := rpc.NewPayload(reply, field)
	if err != nil {
		t.Fatal(err)
	}
	if err := rpc.FromObject(body, payload); err != nil {
		t.Fatal(err)
	}
	if err := rpc.SetPayload(reply, field, payload); err != nil {
		t.Fatal(err)
	}
}
