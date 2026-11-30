package sessions

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"sync/atomic"
	"testing"
	"time"
)

func TestDisconnectCompletesOnlyAfterGatewayAcceptance(t *testing.T) {
	const actor = "11111111-1111-4111-8111-111111111111"
	for _, test := range []struct {
		name     string
		status   int
		response string
		accepted bool
	}{
		{"accepted", http.StatusOK, `{"result":{}}`, true},
		{"authority refused", http.StatusForbidden, `{"result":{}}`, false},
		{"application rejected", http.StatusOK, `{"error":{"code":100}}`, false},
		{"unreadable reply", http.StatusOK, `not JSON`, false},
	} {
		t.Run(test.name, func(t *testing.T) {
			type request struct {
				method, path, key, mode, content, actor string
				err                                     error
			}
			received := make(chan request, 1)
			var calls atomic.Int32
			gateway := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				if calls.Add(1) == 1 {
					var body struct{ User string }
					err := json.NewDecoder(r.Body).Decode(&body)
					received <- request{r.Method, r.URL.Path, r.Header.Get("X-API-Key"), r.Header.Get("X-Centrifugo-Error-Mode"), r.Header.Get("Content-Type"), body.User, err}
				}
				w.WriteHeader(test.status)
				_, _ = w.Write([]byte(test.response))
			}))
			t.Cleanup(gateway.Close)
			store := &ValkeySessionStore{url: gateway.URL, key: "fixture-session-authority", http: gateway.Client()}
			ctx, cancel := context.WithTimeout(t.Context(), 2*time.Second)
			defer cancel()
			if err := store.disconnect(ctx, actor); (err == nil) != test.accepted || ctx.Err() != nil {
				t.Fatalf("disconnect acceptance = %v, deadline error = %v, want %t", err, ctx.Err(), test.accepted)
			}
			if count := calls.Load(); count != 1 {
				t.Fatalf("disconnect made %d gateway requests, want 1", count)
			}
			select {
			case got := <-received:
				if got.err != nil || got.method != http.MethodPost || got.path != "/api/disconnect" ||
					got.key != "fixture-session-authority" || got.mode != "transport" || got.content != "application/json" || got.actor != actor {
					t.Fatalf("gateway received an unexpected disconnect: %+v", got)
				}
			default:
				t.Fatal("disconnect did not reach the gateway")
			}
		})
	}
}
