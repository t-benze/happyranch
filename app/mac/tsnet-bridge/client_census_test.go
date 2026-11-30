package main

// Executable fixtures for scripts/client_census.py. Nothing in this file is
// reachable by go build. The adapter launches this test binary with its normal
// fixed argument and scrubbed environment; no wrapper process owns the helper.
import (
	"context"
	"crypto/tls"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"log"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"os/signal"
	"path/filepath"
	"strings"
	"syscall"
	"testing"
	"time"

	"tailscale.com/derp"
	"tailscale.com/derp/derphttp"
	"tailscale.com/ipn/store/mem"
	"tailscale.com/logtail"
	"tailscale.com/tailcfg"
	"tailscale.com/tsnet"
	"tailscale.com/tstest/integration/testcontrol"
	"tailscale.com/types/key"
	"tailscale.com/types/logger"
)

func TestMain(m *testing.M) {
	if len(os.Args) == 2 && os.Args[1] == "--client-census-oracle" {
		censusNativeOracle()
		os.Exit(0)
	}
	if len(os.Args) == 2 && os.Args[1] == "--home-session-v1" {
		log.SetOutput(io.Discard)
		// As in TestHomeSessionProcessChild, enable production's real flag set.
		flag.CommandLine = flag.NewFlagSet("census-child", flag.ContinueOnError)
		censusSessionChild()
		os.Exit(0) // Never append the Go test runner's PASS to the HRP1 pipe.
	}
	os.Exit(m.Run())
}

// Darwin counterpart of the existing Linux TestListenerCensusOracle. Darwin
// has no Linux abstract Unix namespace. Both IP families are positive controls.
func censusNativeOracle() {
	dir, err := os.MkdirTemp("/tmp", "hr-native-oracle-")
	if err != nil {
		os.Exit(2)
	}
	defer os.RemoveAll(dir)
	for _, address := range [][2]string{{"tcp4", "127.0.0.1:0"}, {"tcp6", "[::1]:0"}, {"unix", filepath.Join(dir, "oracle")}} {
		listener, err := net.Listen(address[0], address[1])
		if err != nil {
			os.Exit(2)
		}
		defer listener.Close()
	}
	fmt.Fprintln(os.Stdout, "READY")
	_, _ = io.Copy(io.Discard, os.Stdin)
}

func censusSessionChild() {
	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGTERM, syscall.SIGINT, syscall.SIGHUP, syscall.SIGQUIT)
	defer stop()
	input, err := homePipeInput(os.Stdin)
	if err != nil {
		_ = writeHomeResult(os.Stdout, homeTrustRefused)
		return
	}
	defer input.(io.Closer).Close()
	interrupt := context.AfterFunc(ctx, func() { _ = input.(io.Closer).Close(); cancelManaged() })
	defer interrupt()
	cfg, err := readHomeSessionLaunch(input)
	if err != nil {
		_ = writeHomeResult(os.Stdout, homeTrustRefused)
		return
	}
	session, err := newHomeSession(cfg)
	if err != nil {
		_ = writeHomeResult(os.Stdout, homeTrustRefused)
		return
	}
	transport, err := prepareHomeProcess(cfg.homeLaunch)
	if err != nil {
		_ = session.Close()
		_ = writeHomeResult(os.Stdout, homeTrustRefused)
		return
	}
	// The existing home_session_test.go override, and ONLY that override.
	// The production destination admission, raw net.Dialer, pinned TLS, roots,
	// session, tsnet and HRP1 owners all run unchanged.
	upstream, err := os.ReadFile(os.Args[0] + ".upstream")
	if err != nil || transport.upstream != "192.168.1.40:28443" {
		_ = session.Close()
		_ = transport.Close()
		_ = writeHomeResult(os.Stdout, homeTrustRefused)
		return
	}
	transport.upstream = strings.TrimSpace(string(upstream))
	if code := session.serve(ctx, input, os.Stdout, transport, cfg); code != 0 {
		_ = writeHomeResult(os.Stdout, code)
	}
}

// The runner starts this process BEFORE the adapter/native host, as its sibling.
// All TLS/control/DERP/peer fixture listeners therefore live outside the census.
func TestClientCensusUpstream(t *testing.T) {
	path := os.Getenv("HR_CLIENT_CENSUS_CONFIG")
	if path == "" {
		return // Child entry, like TestHomeSessionProcessChild; not a test verdict.
	}
	log.SetOutput(io.Discard)
	logtail.Disable()
	ca := makeHomeCA(t, true)
	relay := derp.NewServer(key.NewNode(), logger.Discard)
	defer relay.Close()
	region := &tailcfg.DERPRegion{RegionID: 1, RegionCode: "home", Nodes: []*tailcfg.DERPNode{{Name: "home", RegionID: 1, HostName: homeControlName, IPv4: "192.168.1.40", IPv6: "none", DERPPort: 28443, STUNPort: -1}}}
	control := &testcontrol.Server{Logf: logger.Discard, DERPMap: &tailcfg.DERPMap{Regions: map[int]*tailcfg.DERPRegion{1: region}}, RequireAuthKey: strings.Repeat("ab", 24)}
	upstream := httptest.NewUnstartedServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/derp/latency-check":
			w.WriteHeader(200)
		case "/derp":
			derphttp.Handler(relay).ServeHTTP(w, r)
		default:
			control.ServeHTTP(w, r)
		}
	}))
	control.HTTPTestServer = upstream
	upstream.Config.ErrorLog = log.New(io.Discard, "", 0)
	upstream.TLS = &tls.Config{Certificates: []tls.Certificate{homeLeaf(t, ca, "valid")}}
	upstream.StartTLS()
	defer upstream.Close()
	cfg := homeLaunchFixture(ca.der)
	cfg.JoinKey = strings.Repeat("ab", 24)
	transport, err := prepareHomeProcess(cfg)
	if err != nil {
		t.Fatal("external fixture transport refused")
	}
	defer transport.Close()
	transport.upstream = strings.TrimPrefix(upstream.URL, "https://")
	peer := &tsnet.Server{Dir: t.TempDir(), Store: new(mem.Store), Ephemeral: true,
		ControlURL: cfg.ControlURL, Hostname: "census-peer", AuthKey: cfg.JoinKey,
		Logf: logger.Discard, UserLogf: logger.Discard}
	defer peer.Close()
	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer cancel()
	status, err := peer.Up(ctx)
	if err != nil || len(status.TailscaleIPs) == 0 {
		t.Fatal("external peer join failed")
	}
	listener, err := peer.Listen("tcp", ":443") // Tailnet netstack, outside tree.
	if err != nil {
		t.Fatal("external peer listener failed")
	}
	defer listener.Close()
	server := &http.Server{ErrorLog: log.New(io.Discard, "", 0), Handler: http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "text/event-stream")
		_, _ = io.WriteString(w, "data: census\n\n")
		w.(http.Flusher).Flush()
		<-r.Context().Done()
		_ = os.WriteFile(path+".aborted", []byte("peer observed stream close\n"), 0600)
	})}
	defer server.Close()
	go server.Serve(listener)
	manifest := map[string]any{"pid": os.Getpid(), "ppid": os.Getppid(), "upstream": transport.upstream,
		"caDER": ca.der, "target": status.TailscaleIPs[0].String() + ":443"}
	data, _ := json.Marshal(manifest)
	if os.WriteFile(path+".tmp", data, 0600) != nil || os.Rename(path+".tmp", path) != nil {
		t.Fatal("external fixture readiness failed")
	}
	// Private inherited stdin is the fixture's lifetime capability.
	_, _ = io.Copy(io.Discard, os.Stdin)
	if _, err := os.Stat(filepath.Dir(path)); err != nil {
		t.Fatal("external fixture scratch unavailable")
	}
}
