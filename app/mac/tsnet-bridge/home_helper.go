package main

// The archive never invokes main. Only this separate executable installs roots.
import (
	"bytes"
	"context"
	"crypto/x509"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"log"
	"net"
	"net/http"
	"os"
	"os/signal"
	"path/filepath"
	"strings"
	"syscall"
	"time"
)

const homeTrustRefused = -20
const homeReapprovalRequired = -21
const homeControlURL = "https://" + homeControlName + ":28443"

type homeLaunch struct {
	Recovery       *homeAddressRecovery `json:"recovery,omitempty"`
	Version        int                  `json:"version"`
	CA             []byte               `json:"caDER"`
	DialIP         string               `json:"dialIP"`
	HomeID         string               `json:"homeID"`
	ControlPlaneID string               `json:"controlPlaneID"`
	Fingerprint    string               `json:"fingerprint"`
	ControlURL     string               `json:"controlURL"`
	Hostname       string               `json:"hostname"`
	StateDirectory string               `json:"stateDirectory"`
	JoinKey        string               `json:"joinKey"`
	Target         string               `json:"target"`
}

var errHomeTrust = errors.New("home_trust_refused")

func readHomeLaunch(in io.Reader) (homeLaunch, error) {
	var cfg homeLaunch
	frame, err := readHomeFrame(in)
	if err != nil || frame.kind != homeFrameLaunch || len(frame.data) > 16384 {
		return cfg, errHomeTrust
	}
	data := frame.data
	defer clear(data)
	if !exactHomeObject(data, false) {
		return homeLaunch{}, errHomeTrust
	}
	dec := json.NewDecoder(bytes.NewReader(data))
	dec.DisallowUnknownFields()
	if dec.Decode(&cfg) != nil || dec.Decode(new(any)) != io.EOF {
		return homeLaunch{}, errHomeTrust
	}
	return cfg, nil
}

// Enforce exact key spelling and uniqueness as well as DisallowUnknownFields.
func exactHomeObject(data []byte, recovery bool) bool {
	allowed := []string{"version", "caDER", "dialIP", "homeID", "controlPlaneID", "fingerprint", "controlURL", "hostname", "stateDirectory", "joinKey", "target"}
	if recovery {
		allowed = []string{"previousDialIP", "stableNodeID", "bearer"}
	}
	dec := json.NewDecoder(bytes.NewReader(data))
	token, err := dec.Token()
	if err != nil || token != json.Delim('{') {
		return false
	}
	seen := make(map[string]bool)
	for dec.More() {
		token, err := dec.Token()
		key, ok := token.(string)
		if err != nil || !ok || seen[key] {
			return false
		}
		seen[key] = true
		var raw json.RawMessage
		if dec.Decode(&raw) != nil || bytes.Equal(raw, []byte("null")) {
			return false
		}
		if key == "recovery" && !recovery {
			if !exactHomeObject(raw, true) {
				return false
			}
			continue
		}
		known := false
		for _, name := range allowed {
			if name == key {
				known = true
				break
			}
		}
		if !known {
			return false
		}
	}
	if token, err := dec.Token(); err != nil || token != json.Delim('}') || dec.Decode(new(any)) != io.EOF {
		return false
	}
	for _, name := range allowed {
		if !seen[name] {
			return false
		}
	}
	return true
}

func validHomeID(s string) bool {
	if len(s) == 0 || len(s) > 128 {
		return false
	}
	for _, c := range s {
		if !(c >= 'a' && c <= 'z' || c >= 'A' && c <= 'Z' || c >= '0' && c <= '9' || c == '-' || c == '_') {
			return false
		}
	}
	return true
}

func validateHomeLaunch(cfg homeLaunch) (*x509.CertPool, error) {
	// tlsdial caches this value during package init; Unsetenv cannot revoke it.
	if ambientOverride() || os.Getenv("SSLKEYLOGFILE") != "" || cfg.Version != 2 ||
		cfg.ControlURL != homeControlURL && cfg.ControlURL != homeControlURL+"/" ||
		!validHomeID(cfg.HomeID) || !validHomeID(cfg.ControlPlaneID) ||
		!validHostname(cfg.Hostname) || !filepath.IsAbs(cfg.StateDirectory) ||
		hasControl(cfg.Target) {
		return nil, errHomeTrust
	}
	host, port, err := net.SplitHostPort(cfg.Target)
	if err != nil || host == "" || port != "443" {
		return nil, errHomeTrust
	}
	if cfg.JoinKey != "" {
		key, err := hex.DecodeString(cfg.JoinKey)
		if err != nil || len(key) != 24 || hex.EncodeToString(key) != cfg.JoinKey {
			return nil, errHomeTrust
		}
	}
	if cfg.Recovery != nil {
		r := cfg.Recovery
		if cfg.JoinKey != "" || r.PreviousDialIP == cfg.DialIP ||
			r.StableNodeID == "" || len(r.StableNodeID) > 256 || hasControl(r.StableNodeID) ||
			len(r.Bearer) == 0 || len(r.Bearer) > 4096 || strings.IndexFunc(r.Bearer, func(c rune) bool { return c < 33 || c > 126 }) >= 0 {
			return nil, errHomeTrust
		}
		if _, _, err := admitHomeTransport(cfg.CA, cfg.Fingerprint, r.PreviousDialIP, time.Now()); err != nil {
			return nil, errHomeTrust
		}
	}
	roots, _, err := admitHomeTransport(cfg.CA, cfg.Fingerprint, cfg.DialIP, time.Now())
	if err != nil {
		return nil, errHomeTrust
	}
	return roots, nil
}

func helperMain() {
	// Suppress upstream diagnostics at their destination; never interpolate errors.
	log.SetOutput(io.Discard)
	if len(os.Args) == 2 && os.Args[1] == "--home-session-v1" {
		homeSessionMain(os.Stdin, os.Stdout)
		return
	}
	if len(os.Args) != 2 || os.Args[1] != "--home-bridge-v2" {
		os.Exit(2)
	}
	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGHUP, syscall.SIGINT, syscall.SIGTERM, syscall.SIGQUIT)
	defer stop()
	input, err := homePipeInput(os.Stdin)
	if err != nil {
		_ = writeHomeResult(os.Stdout, homeTrustRefused)
		return
	}
	defer input.(io.Closer).Close()
	interrupt := context.AfterFunc(ctx, func() { _ = input.(io.Closer).Close(); cancelManaged() })
	defer interrupt()
	cfg, err := readHomeLaunch(input)
	if err != nil {
		_ = writeHomeResult(os.Stdout, homeTrustRefused)
		return
	}
	transport, err := prepareHomeProcess(cfg)
	if err != nil {
		_ = writeHomeResult(os.Stdout, homeTrustRefused)
		return
	}
	defer transport.Close()
	code := initHomeProfile(cfg)
	cfg.JoinKey = ""
	if code != 0 {
		_ = writeHomeResult(os.Stdout, code)
		return
	}
	defer closeEngine()
	if transport.ctx.Err() != nil {
		return
	}
	output, finishOutput, err := homePipeOutput(managed.ctx, os.Stdout)
	if err != nil {
		_ = writeHomeResult(os.Stdout, managedStateError)
		return
	}
	defer finishOutput()
	pipe, err := newHomePipe(managed.ctx, input, output, cfg.Target)
	if err != nil {
		_ = writeHomeResult(output, homeTrustRefused)
		return
	}
	defer pipe.close()
	if code = managedUp(120000); code != 0 {
		_ = writeHomeResult(os.Stdout, code)
		return
	}
	if cfg.Recovery != nil {
		ctx, cancel := context.WithTimeout(managed.ctx, 10*time.Second)
		transport := &http.Transport{MaxResponseHeaderBytes: 8192, DisableKeepAlives: true, DialContext: func(ctx context.Context, _, _ string) (net.Conn, error) {
			host, _, _ := net.SplitHostPort(cfg.Target)
			conn, code := managedDialPeer(ctx, host, 443)
			if code != 0 {
				return nil, errManagedState
			}
			return conn, nil
		}}
		client := &http.Client{Transport: transport, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
		err := completeHomeAddressRecovery(ctx, cfg, managed.selfNodeID, managed.profile, client)
		cancel()
		transport.CloseIdleConnections()
		cfg.Recovery.Bearer = ""
		if err != nil {
			_ = writeHomeResult(os.Stdout, managedPeerChanged)
			return
		}
	}
	if pipe.admit(managed.selfNodeID) != nil {
		return
	}
	<-pipe.ctx.Done()
}

// Report the actual Self StableID authenticated during managedUp, never an
// invite field or a connector-supplied identity. This private stdout frame is
// the Mac's saved-grant binding; it carries no credential.
func validHomeNode(node string) bool {
	return node != "" && len(node) <= 256 && strings.IndexFunc(node, func(c rune) bool { return c <= 32 || c >= 127 }) < 0
}

func writeHomeReady(out io.Writer, node string) error {
	if !validHomeNode(node) {
		return errHomeTrust
	}
	return writeHomeFrame(out, homeFrameReady, 0, append(homeWord(0), []byte(node)...))
}
