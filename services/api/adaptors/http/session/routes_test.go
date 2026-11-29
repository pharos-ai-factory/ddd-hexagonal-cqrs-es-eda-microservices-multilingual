package session

import (
	"net/http"
	"testing"
)

func TestLoginRequiresOriginAndSetsPrivateCookie(t *testing.T) {
	handler := newHandler(config())
	if w := request(t, handler, "POST", "/auth/login", `{"password":"code"}`, nil); w.Code != 403 {
		t.Fatal("cross-origin login accepted")
	}
	w := request(t, handler, "POST", "/auth/login", `{"password":"code"}`, map[string]string{"Origin": "http://cafe.local"})
	cookies := w.Result().Cookies()
	if w.Code != 200 || len(cookies) != 1 || !cookies[0].Secure ||
		!cookies[0].HttpOnly || cookies[0].SameSite != http.SameSiteStrictMode {
		t.Fatal("session cookie policy missing")
	}
}

func TestLoginAndLogoutUseTheSameCookiePolicy(t *testing.T) {
	for _, test := range []struct {
		origin string
		secure bool
	}{
		{origin: "http://127.0.0.1:28000"},
		{origin: "http://localhost:28000"},
		{origin: "http://[::1]:28000"},
		{origin: "http://host.docker.internal:28000"},
		{origin: "http://localhost.example:28000", secure: true},
		{origin: "http://host.docker.internal.example:28000", secure: true},
		{origin: "https://localhost:28000", secure: true},
	} {
		t.Run(test.origin, func(t *testing.T) {
			cfg := config()
			cfg.Origins = []string{test.origin}
			handler := newHandler(cfg)
			headers := map[string]string{"Origin": test.origin}
			login := request(t, handler, "POST", "/auth/login", `{"password":"code"}`, headers)
			logout := request(t, handler, "POST", "/auth/logout", "", headers)
			issued, expired := login.Result().Cookies(), logout.Result().Cookies()
			if login.Code != 200 || logout.Code != 200 || len(issued) != 1 || len(expired) != 1 {
				t.Fatal("expected one cookie from login and logout")
			}
			if issued[0].Secure != test.secure || expired[0].Secure != test.secure ||
				issued[0].MaxAge != 3600 || expired[0].MaxAge != -1 || expired[0].Value != "" ||
				issued[0].Name != expired[0].Name || issued[0].Path != expired[0].Path ||
				!expired[0].HttpOnly || expired[0].SameSite != issued[0].SameSite {
				t.Fatalf("unexpected session cookies: issued %v, expired %v", issued[0], expired[0])
			}
		})
	}
}

func TestLoginRejectsTrailingJSONAndUnknownFields(t *testing.T) {
	handler := newHandler(config())
	for _, body := range []string{`{"password":"code"}{}`, `{"password":"code","extra":true}`} {
		if w := request(t, handler, "POST", "/auth/login", body, map[string]string{"Origin": "http://cafe.local"}); w.Code != 401 {
			t.Fatal("malformed login accepted")
		}
	}
}
