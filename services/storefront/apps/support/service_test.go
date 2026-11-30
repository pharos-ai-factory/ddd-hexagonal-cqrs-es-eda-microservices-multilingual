package support

import (
	"context"
	"errors"
	"os"
	"sync/atomic"
	"testing"
)

func TestNonDevelopmentCompositionIsRejectedBeforeConnecting(t *testing.T) {
	for _, environment := range []string{"", "staging", "production"} {
		t.Run(environment, func(t *testing.T) {
			t.Setenv("APP_ENV", environment)
			service, err := Open("menu")
			if err == nil || service != nil {
				t.Fatal("reference accepted a non-development environment")
			}
		})
	}
}

func TestRunDoesNotStartWorkersWhenPrivateQueryListenerFails(t *testing.T) {
	setQueryLifecycleEnvironment(t)
	ctx, cancel := context.WithCancel(t.Context())
	t.Cleanup(cancel)
	listenErr := errors.New("query listener unavailable")
	var workerStarts atomic.Int32
	service := &StorefrontRuntime{
		Context: ctx,
		cancel:  cancel,
		ListenQueries: func() (func(), error) {
			return nil, listenErr
		},
		RequestWorkers: map[string]func(context.Context, string){"menu": func(context.Context, string) {
			workerStarts.Add(1)
		}},
	}
	// Run joins every worker it starts before returning.
	if err := service.Run(); !errors.Is(err, listenErr) || ctx.Err() == nil || workerStarts.Load() != 0 {
		t.Fatalf("run returned %v, context error %v, workers started %d", err, ctx.Err(), workerStarts.Load())
	}
}

func TestRunDrainsPrivateQueryListenerWhenLaterStartupFails(t *testing.T) {
	setQueryLifecycleEnvironment(t)
	ctx, cancel := context.WithCancel(t.Context())
	t.Cleanup(cancel)
	var closed atomic.Bool
	var workerStarts atomic.Int32
	service := &StorefrontRuntime{
		Context: ctx,
		cancel:  cancel,
		ListenQueries: func() (func(), error) {
			return func() { closed.Store(true) }, nil
		},
		RequestWorkers: map[string]func(context.Context, string){"menu": func(context.Context, string) {
			workerStarts.Add(1)
		}},
	}
	if err := service.Run(); err == nil || err.Error() != "request worker bound outside its owner" || !closed.Load() || ctx.Err() == nil || workerStarts.Load() != 0 {
		t.Fatalf("run returned %v, listener closed %t, context error %v, workers started %d", err, closed.Load(), ctx.Err(), workerStarts.Load())
	}
}

func setQueryLifecycleEnvironment(t *testing.T) {
	t.Helper()
	t.Setenv("REALTIME_GATEWAY_URL", "http://127.0.0.1:9090")
	t.Setenv("REALTIME_GATEWAY_URL_FILE", "")
	if err := os.Unsetenv("REALTIME_GATEWAY_URL_FILE"); err != nil {
		t.Fatal(err)
	}
}
