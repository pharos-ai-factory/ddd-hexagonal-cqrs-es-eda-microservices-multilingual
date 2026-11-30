package support

import (
	"errors"
	"net"
	"syscall"
	"testing"
)

// ListenOnLoopback retries port selection if another process binds the released address first.
func ListenOnLoopback(t *testing.T, bind func(string) (func(), error)) (string, func()) {
	t.Helper()
	for range 5 {
		reserved, err := net.Listen("tcp", "127.0.0.1:0")
		if err != nil {
			t.Fatal(err)
		}
		address := reserved.Addr().String()
		if err := reserved.Close(); err != nil {
			t.Fatal(err)
		}
		stop, err := bind(address)
		if errors.Is(err, syscall.EADDRINUSE) {
			continue
		}
		if err != nil {
			t.Fatal(err)
		}
		return address, stop
	}
	t.Fatal("could not acquire a loopback port")
	return "", nil
}
