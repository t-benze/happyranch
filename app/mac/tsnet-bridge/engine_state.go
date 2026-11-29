package main

// Shared by the C archive and the standalone listener-free helper. Keeping
// process state and shutdown here also permits pure-Go Darwin qualification.
import (
	"context"
	"net"
	"sync"

	"tailscale.com/tsnet"
)

var (
	srv       *tsnet.Server
	srvMu     sync.Mutex
	dialCtx   context.Context
	dialCxl   context.CancelFunc
	lastError string
	errorMu   sync.Mutex

	// Connection handle table for duplex conns
	connMu     sync.Mutex
	connTable  = make(map[int32]net.Conn)
	nextConnID int32
)

func setLastError(message string) { errorMu.Lock(); lastError = message; errorMu.Unlock() }

func closeEngine() {
	srvMu.Lock()
	pendingCloses++
	srvMu.Unlock()
	defer func() {
		srvMu.Lock()
		pendingCloses--
		srvMu.Unlock()
	}()
	cancelManaged()
	closeAllConnections()
	opMu.Lock()
	defer opMu.Unlock()
	srvMu.Lock()
	m := managed
	if m != nil {
		m.cancel()
		m.ready = false
		engineGeneration++
	}
	srvMu.Unlock()
	if m != nil {
		closeAllConnections()
		if !m.closeServer() {
			managedResult(managedStateError)
			return
		}
		if err := m.profile.close(); err != nil {
			m.closeFailed = true
			managedResult(managedStateError)
			return
		}
		srvMu.Lock()
		managed = nil
		dialCtx = nil
		dialCxl = nil
		srvMu.Unlock()
		managedResult(0)
		return
	}
	srvMu.Lock()
	defer srvMu.Unlock()
	if dialCxl != nil {
		dialCxl()
	}
	if srv != nil {
		srv.Close()
		srv = nil
	}
	setLastError("")
}

func main() { helperMain() }
