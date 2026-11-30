package http

import (
	"context"
	"encoding/base64"
	"encoding/json"
	"maps"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	rpc "github.com/pharos-ai-factory/ddd-hexagonal-cqrs-es-eda-microservices-multilingual/services/api/adaptors/messaging"
	pb "github.com/pharos-ai-factory/ddd-hexagonal-cqrs-es-eda-microservices-multilingual/services/api/adaptors/messaging/generated/cafe/requests/v1"
	contract "github.com/pharos-ai-factory/ddd-hexagonal-cqrs-es-eda-microservices-multilingual/services/api/adaptors/openapi"
	check "github.com/pharos-ai-factory/ddd-hexagonal-cqrs-es-eda-microservices-multilingual/services/api/tests/httpcontract"
)

func TestPublishedQueriesRejectMismatchedOwnerReplies(t *testing.T) {
	document := contract.Document("api")
	queries := 0
	for path, item := range document.Paths.Map() {
		owner, _ := item.Extensions["x-owner"].(string)
		if owner == "" || item.Get == nil {
			continue
		}
		queries++
		operation := item.Get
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
	if queries != 16 {
		t.Fatalf("exercised %d owner queries, want all 16 published queries", queries)
	}
}

func TestPublishedListsPreserveResourceScopedCursors(t *testing.T) {
	document := contract.Document("api")
	const nextID = "22222222-2222-4222-8222-222222222222"
	const itemID = "33333333-3333-4333-8333-333333333333"
	lists := 0
	for path, item := range document.Paths.Map() {
		owner, _ := item.Extensions["x-owner"].(string)
		if owner == "" || item.Get == nil || !strings.HasPrefix(item.Get.OperationID, "list") {
			continue
		}
		lists++
		t.Run(item.Get.OperationID, func(t *testing.T) {
			resource := strings.TrimPrefix(path, "/api")
			cursor := base64.RawURLEncoding.EncodeToString([]byte("1|" + resource + "|" + contractID))
			nextCursor := base64.RawURLEncoding.EncodeToString([]byte("1|" + resource + "|" + nextID))
			name, _ := queryPayloadName(item.Get.OperationID)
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
				if err != nil || operationID != item.Get.OperationID {
					t.Fatalf("expected %s query, got %s (%v)", item.Get.OperationID, operationID, err)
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
				return nil, nil
			})
			invalidHandler := invalidConfig.Handler()
			otherResource := "/v1/menu/drinks"
			if resource == otherResource {
				otherResource = "/v1/ordering/orders"
			}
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
	if lists != 8 {
		t.Fatalf("exercised %d owner lists, want all 8 published lists", lists)
	}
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
