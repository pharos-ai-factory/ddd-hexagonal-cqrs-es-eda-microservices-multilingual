package support

import (
	"context"
	"errors"
	"os"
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
	service := &StorefrontRuntime{
		Context: ctx,
		cancel:  cancel,
		ListenQueries: func() (func(), error) {
			return nil, listenErr
		},
		RequestWorkers: map[string]func(context.Context, string){"menu": func(context.Context, string) {
			t.Error("request worker started after query listener failed")
		}},
	}
	if err := service.Run(); !errors.Is(err, listenErr) || ctx.Err() == nil {
		t.Fatalf("run returned %v, context error %v", err, ctx.Err())
	}
}

func TestRunDrainsPrivateQueryListenerWhenLaterStartupFails(t *testing.T) {
	setQueryLifecycleEnvironment(t)
	ctx, cancel := context.WithCancel(t.Context())
	t.Cleanup(cancel)
	closed := false
	service := &StorefrontRuntime{
		Context: ctx,
		cancel:  cancel,
		ListenQueries: func() (func(), error) {
			return func() { closed = true }, nil
		},
		RequestWorkers: map[string]func(context.Context, string){"menu": func(context.Context, string) {
			t.Error("request worker started without an owning database")
		}},
	}
	if err := service.Run(); err == nil || err.Error() != "request worker bound outside its owner" || !closed || ctx.Err() == nil {
		t.Fatalf("run returned %v, listener closed %t, context error %v", err, closed, ctx.Err())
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
