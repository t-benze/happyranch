package main

import (
	"bytes"
	"context"
	"encoding/binary"
	"io"
	"net"
	"os"
	"sync"
	"testing"
	"time"

	"tailscale.com/tsnet"
)

func TestHomePipeFrameValidation(t *testing.T) {
	for _, kind := range []byte{homeFrameLaunch, homeFrameReady, homeFrameState, homeFrameOpen, homeFrameData, homeFrameCredit, homeFrameClose} {
		var raw bytes.Buffer
		id := uint32(1)
		if kind <= homeFrameState {
			id = 0
		}
		_ = writeHomeFrame(&raw, kind, id, homeWord(1))
		valid := bytes.Clone(raw.Bytes())
		for _, scenario := range []string{"valid", "version", "unknown-type", "flags", "wrong-id", "even-id", "oversize", "empty", "truncated"} {
			t.Run(string(rune('0'+kind))+"/"+scenario, func(t *testing.T) {
				data := bytes.Clone(valid)
				switch scenario {
				case "version":
					data[3] = '0'
				case "unknown-type":
					data[4] = 255
				case "flags":
					data[5] = 1
				case "wrong-id":
					if id == 0 {
						data[11] = 1
					} else {
						data[11] = 0
					}
				case "even-id":
					binary.BigEndian.PutUint32(data[8:12], 2)
				case "oversize":
					binary.BigEndian.PutUint32(data[12:16], homeSessionLaunchLimit+1)
					data = append(data[:16], make([]byte, homeSessionLaunchLimit+1)...)
				case "empty":
					clear(data[12:16])
				case "truncated":
					data = data[:len(data)-1]
				}
				frame, err := readHomeFrame(bytes.NewReader(data))
				if (err == nil) != (scenario == "valid") {
					t.Fatal("closed frame admission violated")
				}
				if err == nil && (frame.kind != kind || frame.id != id || !bytes.Equal(frame.data, homeWord(1))) {
					t.Fatal("frame bytes changed")
				}
			})
		}
	}
}

func TestHomePipeRefusedTargetsAndEOF(t *testing.T) {
	for _, target := range []string{"", "100.64.0.1:80", "100.64.0.1:8443", "100.64.0.1:443\n", "missing-port"} {
		if p, err := newHomePipe(context.Background(), bytes.NewReader(nil), io.Discard, target); err == nil || p != nil {
			t.Fatal("non-runtime target admitted")
		}
	}
	input, parent := io.Pipe()
	p, err := newHomePipe(context.Background(), input, io.Discard, "100.64.0.1:443")
	if err != nil {
		t.Fatal(err)
	}
	parent.Close()
	select {
	case <-p.ctx.Done():
	case <-time.After(time.Second):
		t.Fatal("parent EOF left admission alive")
	}
	p.close()
}

// Called inside the existing isolated two-node memory control/DERP fixture.
// All peer lookups, current-map validation and TCP dials are production paths.
func exerciseHomePipe(t *testing.T, caller, peer *tsnet.Server, parent context.Context, host string) {
	t.Helper()
	listener, err := peer.Listen("tcp", ":443") // userspace tailnet endpoint
	if err != nil {
		t.Fatal(err)
	}
	var echoWorkers sync.WaitGroup
	accepted := make(chan net.Conn, 64)
	acceptDone := make(chan struct{})
	go func() {
		defer close(acceptDone)
		for {
			c, err := listener.Accept()
			if err != nil {
				return
			}
			accepted <- c
			echoWorkers.Add(1)
			go func() { defer echoWorkers.Done(); defer c.Close(); _, _ = io.Copy(c, c) }()
		}
	}()
	defer func() {
		listener.Close()
		<-acceptDone
		for {
			select {
			case c := <-accepted:
				c.Close()
			default:
				echoWorkers.Wait()
				return
			}
		}
	}()
	ctx, cancel := context.WithCancel(parent)
	defer cancel()
	engine, ok := caller.Sys().Engine.GetOK()
	dialer, dok := caller.Sys().Dialer.GetOK()
	if !ok || !dok {
		t.Fatal("real netstack unavailable")
	}
	m := &managedEngine{server: caller, ctx: ctx, cancel: cancel, ready: true, engine: engine, dialTCP: dialer.NetstackDialTCP}
	srvMu.Lock()
	engineGeneration++
	m.generation = engineGeneration
	managed = m
	srvMu.Unlock()
	defer func() { srvMu.Lock(); managed = nil; srvMu.Unlock() }()
	input, commands := io.Pipe()
	frames, output := io.Pipe()
	p, err := newHomePipe(ctx, input, output, net.JoinHostPort(host, "443"))
	if err != nil {
		t.Fatal(err)
	}
	defer func() { commands.Close(); frames.Close(); output.Close(); p.close() }()
	replies := make(chan homePipeFrame, 256)
	go func() {
		for {
			f, err := readHomeFrame(frames)
			if err != nil {
				return
			}
			replies <- f
		}
	}()
	if p.admit("native-node") != nil {
		t.Fatal("ready failed")
	}
	next := func(kind byte, id uint32) homePipeFrame {
		t.Helper()
		deadline := time.NewTimer(5 * time.Second)
		defer deadline.Stop()
		for {
			select {
			case f := <-replies:
				if f.kind == kind && f.id == id {
					return f
				}
			case <-deadline.C:
				t.Fatalf("missing runtime frame kind=%d id=%d", kind, id)
				return homePipeFrame{}
			}
		}
	}
	send := func(kind byte, id uint32, data []byte) {
		t.Helper()
		if writeHomeFrame(commands, kind, id, data) != nil {
			t.Fatal("parent frame failed")
		}
	}
	_ = next(homeFrameReady, 0)
	for id := uint32(1); id <= 63; id += 2 {
		send(homeFrameOpen, id, homeWord(3000))
		if !bytes.Equal(next(homeFrameOpen, id).data, homeWord(0)) {
			t.Fatal("admitted peer open refused")
		}
	}
	assertHomeListenerCensus(t, os.Getpid(), "successful-stream-open")
	send(homeFrameOpen, 65, homeWord(3000))
	if bytes.Equal(next(homeFrameOpen, 65).data, homeWord(0)) {
		t.Fatal("stream count cap lost")
	}
	// A full downstream window must not stop another stream. Then cancellation
	// of that slow stream must unblock its owned peer without stopping its sibling.
	block := bytes.Repeat([]byte{0, 255, 128, 1}, homePipeWindow/4)
	for offset := 0; offset < len(block); offset += homePipeChunk {
		send(homeFrameData, 1, block[offset:offset+homePipeChunk])
	}
	var received []byte
	for len(received) < len(block) {
		received = append(received, next(homeFrameData, 1).data...)
	}
	if !bytes.Equal(received, block) {
		t.Fatal("fragmented binary order changed")
	}
	send(homeFrameData, 3, []byte("sibling"))
	if !bytes.Equal(next(homeFrameData, 3).data, []byte("sibling")) {
		t.Fatal("zero-credit stream blocked sibling")
	}
	send(homeFrameClose, 1, homeWord(0))
	if bytes.Equal(next(homeFrameClose, 1).data, homeWord(0)) {
		t.Fatal("cancelled stream reported successful EOF")
	}
	assertHomeListenerCensus(t, os.Getpid(), "successful-stream-abort")
	send(homeFrameData, 3, []byte("after-abort"))
	if !bytes.Equal(next(homeFrameData, 3).data, []byte("after-abort")) {
		t.Fatal("stream abort cancelled sibling")
	}
	commands.Close()
	select {
	case <-p.ctx.Done():
	case <-time.After(time.Second):
		t.Fatal("EOF did not cancel open streams")
	}
	p.close()
	assertHomeListenerCensus(t, os.Getpid(), "stream-teardown")
	t.Log("32 pinned streams, stream cap, binary byte order, credit isolation, independent abort and parent EOF passed")
}
