package realtime

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"

	"github.com/pharos-ai-factory/ddd-hexagonal-cqrs-es-eda-microservices-multilingual/services/storefront/adaptors/persistence/postgres"
)

func TestPublishRealtimePreservesCommittedBytesAndGatewayOutcome(t *testing.T) {
	const publicationID = "11111111-1111-4111-8111-111111111111"
	dispatch := postgres.RealtimeDispatch{ID: publicationID, Body: []byte{0, 1, 255}}
	for _, test := range []struct {
		name     string
		status   int
		response string
		accepted bool
	}{
		{"accepted", http.StatusOK, `{"result":{}}`, true},
		{"gateway unavailable", http.StatusServiceUnavailable, `{"error":{"code":100}}`, false},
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
			gateway := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				var body map[string]string
				err := json.NewDecoder(r.Body).Decode(&body)
				received <- request{r.Method, r.URL.Path, r.Header.Get("X-API-Key"), r.Header.Get("X-Centrifugo-Error-Mode"), r.Header.Get("Content-Type"), body, err}
				w.WriteHeader(test.status)
				_, _ = w.Write([]byte(test.response))
			}))
			t.Cleanup(gateway.Close)
			if err := publishRealtime(t.Context(), gateway.Client(), gateway.URL, "fixture-publisher", dispatch); (err == nil) != test.accepted {
				t.Fatalf("publication acceptance = %v, want %t", err, test.accepted)
			}
			select {
			case got := <-received:
				if got.err != nil || got.method != http.MethodPost || got.path != "/api/publish" ||
					got.key != "fixture-publisher" || got.mode != "transport" || got.content != "application/json" ||
					len(got.body) != 2 || got.body["idempotency_key"] != publicationID || got.body["b64data"] != "AAH/" {
					t.Fatalf("gateway received an unexpected publication: %+v", got)
				}
			default:
				t.Fatal("publication did not reach the gateway")
			}
		})
	}
}
