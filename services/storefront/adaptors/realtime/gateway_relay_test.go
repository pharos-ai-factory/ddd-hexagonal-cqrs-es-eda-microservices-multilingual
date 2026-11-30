package realtime

import (
	"context"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"sync/atomic"
	"testing"
	"time"

	"github.com/pharos-ai-factory/ddd-hexagonal-cqrs-es-eda-microservices-multilingual/services/storefront/adaptors/persistence/postgres"
)

func TestPublishRealtimePreservesCommittedBytesAndGatewayOutcome(t *testing.T) {
	const publicationID = "11111111-1111-4111-8111-111111111111"
	// The gateway derives the delivery channel from the publisher authority and encoded envelope.
	dispatch := postgres.RealtimeDispatch{ID: publicationID, Channel: "cafe:menu", Body: []byte{0, 1, 255, 254}}
	for _, test := range []struct {
		name     string
		status   int
		response string
		accepted bool
	}{
		{"accepted", http.StatusOK, `{"result":{}}`, true},
		{"gateway unavailable", http.StatusServiceUnavailable, `{"result":{}}`, false},
		{"publication rejected", http.StatusOK, `{"error":{"code":100}}`, false},
		{"unreadable reply", http.StatusOK, `not JSON`, false},
	} {
		t.Run(test.name, func(t *testing.T) {
			type request struct {
				method, path, key, mode, content string
				body                             map[string]string
				err                              error
			}
			received := make(chan request, 1)
			var calls atomic.Int32
			gateway := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				if calls.Add(1) == 1 {
					var body map[string]string
					payload, err := io.ReadAll(r.Body)
					if err == nil {
						err = json.Unmarshal(payload, &body)
					}
					received <- request{r.Method, r.URL.Path, r.Header.Get("X-API-Key"), r.Header.Get("X-Centrifugo-Error-Mode"), r.Header.Get("Content-Type"), body, err}
				}
				w.WriteHeader(test.status)
				_, _ = w.Write([]byte(test.response))
			}))
			t.Cleanup(gateway.Close)
			ctx, cancel := context.WithTimeout(t.Context(), 2*time.Second)
			defer cancel()
			if err := publishRealtime(ctx, gateway.Client(), gateway.URL, "fixture-publisher", dispatch); (err == nil) != test.accepted || ctx.Err() != nil {
				t.Fatalf("publication acceptance = %v, deadline error = %v, want %t", err, ctx.Err(), test.accepted)
			}
			if count := calls.Load(); count != 1 {
				t.Fatalf("publication made %d gateway requests, want 1", count)
			}
			select {
			case got := <-received:
				if got.err != nil || got.method != http.MethodPost || got.path != "/api/publish" ||
					got.key != "fixture-publisher" || got.mode != "transport" || got.content != "application/json" ||
					len(got.body) != 2 || got.body["idempotency_key"] != publicationID || got.body["b64data"] != "AAH//g==" {
					t.Fatalf("gateway received an unexpected publication: %+v", got)
				}
			default:
				t.Fatal("publication did not reach the gateway")
			}
		})
	}
}
