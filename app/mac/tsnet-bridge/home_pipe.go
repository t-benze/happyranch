package main

// HRP1 is private inherited stdin/stdout IPC, shared by both GUI adapters.
// There is no address, listener, arbitrary target, or protocol fallback.
import (
	"bytes"
	"context"
	"encoding/binary"
	"errors"
	"io"
	"net"
	"os"
	"sync"
	"time"

	"golang.org/x/sys/unix"
)

const (
	homeFrameLaunch byte = iota + 1
	homeFrameReady
	homeFrameState
	homeFrameOpen
	homeFrameData
	homeFrameCredit
	homeFrameClose
)

const homePipeWindow = 65536
const homePipeChunk = 16384
const homePipeStreams = 32

type homePipeFrame struct {
	kind byte
	id   uint32
	data []byte
}

func readHomeFrame(in io.Reader) (homePipeFrame, error) {
	var h [16]byte
	if _, err := io.ReadFull(in, h[:]); err != nil {
		return homePipeFrame{}, err
	}
	kind, id, size := h[4], binary.BigEndian.Uint32(h[8:12]), binary.BigEndian.Uint32(h[12:])
	limit := uint32(0)
	switch kind {
	case homeFrameLaunch:
		limit = homeSessionLaunchLimit
	case homeFrameReady:
		limit = 260
	case homeFrameState:
		limit = homeSessionStateLimit
	case homeFrameOpen, homeFrameCredit, homeFrameClose:
		limit = 4
	case homeFrameData:
		limit = homePipeChunk
	}
	if string(h[:4]) != "HRP1" || !bytes.Equal(h[5:8], []byte{0, 0, 0}) || size == 0 || size > limit ||
		((kind == homeFrameOpen || kind == homeFrameCredit || kind == homeFrameClose) && size != 4) ||
		((id == 0) != (kind == homeFrameLaunch || kind == homeFrameReady || kind == homeFrameState)) || id > 0x7fffffff || (id != 0 && id%2 == 0) {
		return homePipeFrame{}, errHomeTrust
	}
	f := homePipeFrame{kind: kind, id: id, data: make([]byte, size)}
	_, err := io.ReadFull(in, f.data)
	return f, err
}

func writeHomeFrame(out io.Writer, kind byte, id uint32, data []byte) error {
	var h [16]byte
	copy(h[:4], "HRP1")
	h[4] = kind
	binary.BigEndian.PutUint32(h[8:12], id)
	binary.BigEndian.PutUint32(h[12:], uint32(len(data)))
	for _, part := range [][]byte{h[:], data} {
		for len(part) > 0 {
			n, err := out.Write(part)
			if err != nil {
				return err
			}
			if n <= 0 || n > len(part) {
				return io.ErrShortWrite
			}
			part = part[n:]
		}
	}
	return nil
}

func homeWord(value int) []byte {
	var data [4]byte
	binary.BigEndian.PutUint32(data[:], uint32(value))
	return data[:]
}

func writeHomeResult(out io.Writer, code int) error {
	return writeHomeFrame(out, homeFrameReady, 0, homeWord(code))
}

// os.Stdout itself is a blocking inherited fd. The nonblocking duplicate allows
// deadlines and cancellation to interrupt a parent that stops draining output.
func homePipeOutput(ctx context.Context, out io.Writer) (io.Writer, func(), error) {
	file, ok := out.(*os.File)
	if !ok {
		return out, func() {}, nil
	}
	fd, err := unix.Dup(int(file.Fd()))
	if err != nil {
		return nil, nil, err
	}
	if err = unix.SetNonblock(fd, true); err != nil {
		unix.Close(fd)
		return nil, nil, err
	}
	pollable := os.NewFile(uintptr(fd), "home-pipe-output")
	if err = pollable.SetWriteDeadline(time.Time{}); err != nil {
		pollable.Close()
		return nil, nil, err
	}
	stop := context.AfterFunc(ctx, func() { _ = pollable.SetWriteDeadline(time.Now()) })
	return pollable, func() { stop(); _ = pollable.Close() }, nil
}

type homePipe struct {
	ctx     context.Context
	cancel  context.CancelFunc
	in      io.Reader
	out     io.Writer
	host    string
	mu      sync.Mutex
	writeMu sync.Mutex
	streams map[uint32]*homePipeStream
	last    uint32
	ready   bool
	wg      sync.WaitGroup
	done    chan struct{}
}

type homePipeStream struct {
	pipe          *homePipe
	id            uint32
	ctx           context.Context
	cancel        context.CancelFunc
	conn          net.Conn
	opened        bool
	input         []byte
	receiveCredit int
	sendCredit    int
	inputWake     chan struct{}
	creditWake    chan struct{}
}

func homePipeInput(in io.Reader) (io.Reader, error) {
	file, ok := in.(*os.File)
	if !ok {
		return in, nil
	}
	fd, err := unix.Dup(int(file.Fd()))
	if err != nil {
		return nil, err
	}
	if err = unix.SetNonblock(fd, true); err != nil {
		unix.Close(fd)
		return nil, err
	}
	input := os.NewFile(uintptr(fd), "home-pipe-input")
	if err = input.SetReadDeadline(time.Time{}); err != nil {
		input.Close()
		return nil, err
	}
	return input, nil
}

func newHomePipe(parent context.Context, in io.Reader, out io.Writer, target string) (*homePipe, error) {
	host, port, err := net.SplitHostPort(target)
	if err != nil || host == "" || port != "443" || hasControl(target) {
		return nil, errHomeTrust
	}
	input, err := homePipeInput(in)
	if err != nil {
		return nil, err
	}
	ctx, cancel := context.WithCancel(parent)
	p := &homePipe{ctx: ctx, cancel: cancel, in: input, out: out, host: host, streams: make(map[uint32]*homePipeStream), done: make(chan struct{})}
	go func() {
		// Runtime-pollable pipe reads must stop even while the parent keeps its
		// write end open during signal/error teardown.
		stop := context.AfterFunc(ctx, func() {
			if c, ok := input.(io.Closer); ok {
				_ = c.Close()
			}
		})
		defer stop()
		p.read()
	}()
	return p, nil
}

func (p *homePipe) close() {
	p.cancel()
	if input, ok := p.in.(io.Closer); ok {
		_ = input.Close()
	}
	p.mu.Lock()
	for _, s := range p.streams {
		s.cancel()
		if s.conn != nil {
			_ = s.conn.Close()
		}
	}
	p.mu.Unlock()
	<-p.done
	p.wg.Wait()
}

func (p *homePipe) send(kind byte, id uint32, data []byte) error {
	p.writeMu.Lock()
	defer p.writeMu.Unlock()
	if p.ctx.Err() != nil {
		return p.ctx.Err()
	}
	if file, ok := p.out.(interface{ SetWriteDeadline(time.Time) error }); ok {
		if err := file.SetWriteDeadline(time.Now().Add(10 * time.Second)); err != nil {
			p.cancel()
			return err
		}
	}
	if p.ctx.Err() != nil {
		return p.ctx.Err()
	}
	err := writeHomeFrame(p.out, kind, id, data)
	if err != nil {
		p.cancel()
		cancelManaged()
	}
	return err
}

func (p *homePipe) admit(node string) error {
	p.mu.Lock()
	p.ready = true
	p.mu.Unlock()
	if !validHomeNode(node) {
		return errHomeTrust
	}
	return p.send(homeFrameReady, 0, append(homeWord(0), []byte(node)...))
}

func (p *homePipe) read() {
	defer close(p.done)
	defer p.cancel()
	defer cancelManaged()
	for {
		f, err := readHomeFrame(p.in)
		if err != nil {
			return
		}
		if f.kind < homeFrameOpen || f.kind > homeFrameClose {
			return
		}
		p.mu.Lock()
		if !p.ready || p.ctx.Err() != nil {
			p.mu.Unlock()
			return
		}
		if f.kind == homeFrameOpen {
			ms := binary.BigEndian.Uint32(f.data)
			if f.id <= p.last || ms == 0 || ms > 10000 {
				p.mu.Unlock()
				return
			}
			p.last = f.id
			if len(p.streams) >= homePipeStreams {
				p.mu.Unlock()
				if p.send(homeFrameOpen, f.id, homeWord(managedUnavailable)) != nil {
					return
				}
				continue
			}
			ctx, cancel := context.WithCancel(p.ctx)
			s := &homePipeStream{pipe: p, id: f.id, ctx: ctx, cancel: cancel, receiveCredit: homePipeWindow, sendCredit: homePipeWindow, inputWake: make(chan struct{}, 1), creditWake: make(chan struct{}, 1)}
			p.streams[f.id] = s
			p.wg.Add(1)
			p.mu.Unlock()
			go s.run(time.Duration(ms) * time.Millisecond)
			continue
		}
		s := p.streams[f.id]
		if f.id > p.last {
			p.mu.Unlock()
			return
		}
		if s == nil || s.ctx.Err() != nil {
			p.mu.Unlock()
			continue
		} // crossed retirement frames
		switch f.kind {
		case homeFrameClose:
			s.cancel()
			if s.conn != nil {
				_ = s.conn.Close()
			}
		case homeFrameData:
			if !s.opened || len(f.data) > s.receiveCredit {
				p.mu.Unlock()
				return
			}
			s.receiveCredit -= len(f.data)
			s.input = append(s.input, f.data...)
			select {
			case s.inputWake <- struct{}{}:
			default:
			}
		case homeFrameCredit:
			credit := int(binary.BigEndian.Uint32(f.data))
			if !s.opened || credit == 0 || credit > homePipeWindow-s.sendCredit {
				p.mu.Unlock()
				return
			}
			s.sendCredit += credit
			select {
			case s.creditWake <- struct{}{}:
			default:
			}
		}
		p.mu.Unlock()
	}
}

func (s *homePipeStream) run(timeout time.Duration) {
	p := s.pipe
	defer p.wg.Done()
	defer func() {
		s.cancel()
		p.mu.Lock()
		delete(p.streams, s.id)
		p.mu.Unlock()
	}()
	ctx, cancel := context.WithTimeout(s.ctx, timeout)
	remote, code := managedDialPeer(ctx, p.host, 443)
	cancel()
	if remote != nil {
		defer remote.Close()
	}
	p.mu.Lock()
	s.conn, s.opened = remote, code == 0 && s.ctx.Err() == nil
	opened := s.opened
	p.mu.Unlock()
	if !opened && code == 0 {
		code = managedCanceled
	}
	if p.send(homeFrameOpen, s.id, homeWord(code)) != nil || !opened {
		return
	}
	stop := context.AfterFunc(s.ctx, func() { _ = remote.Close() })
	defer stop()
	// Peer-map retirement closes even a quiet SSE read. Product revocation stays
	// connector-owned; this only revalidates the admitted network identity.
	workers := make(chan struct{}, 2)
	go func() { defer func() { workers <- struct{}{}; s.cancel() }(); s.writeRemote(remote) }()
	go func() {
		defer func() { workers <- struct{}{}; s.cancel() }()
		ticker := time.NewTicker(2 * time.Second)
		defer ticker.Stop()
		for {
			select {
			case <-s.ctx.Done():
				return
			case <-ticker.C:
				if !s.validate(remote) {
					return
				}
			}
		}
	}()
	result := s.readRemote(remote)
	s.cancel()
	_ = remote.Close()
	<-workers
	<-workers
	_ = p.send(homeFrameClose, s.id, homeWord(result))
}

func (s *homePipeStream) validate(remote net.Conn) bool {
	peer, ok := remote.(*managedConnection)
	if !ok {
		return false
	}
	ctx, cancel := context.WithTimeout(s.ctx, 10*time.Second)
	defer cancel()
	return peer.validate(ctx) == 0
}

func (s *homePipeStream) writeRemote(remote net.Conn) {
	p := s.pipe
	for {
		p.mu.Lock()
		data := s.input
		s.input = nil
		p.mu.Unlock()
		if len(data) == 0 {
			select {
			case <-s.ctx.Done():
				return
			case <-s.inputWake:
				continue
			}
		}
		if s.ctx.Err() != nil || !s.validate(remote) {
			return
		}
		if remote.SetWriteDeadline(time.Now().Add(10*time.Second)) != nil {
			return
		}
		if _, err := io.Copy(remote, bytes.NewReader(data)); err != nil {
			return
		}
		p.mu.Lock()
		s.receiveCredit += len(data)
		p.mu.Unlock()
		if p.send(homeFrameCredit, s.id, homeWord(len(data))) != nil {
			return
		}
	}
}

func (s *homePipeStream) readRemote(remote net.Conn) int {
	p := s.pipe
	buf := make([]byte, homePipeChunk)
	for {
		// Do not consume remote bytes without downstream credit. A full window
		// has a bounded grace; an idle peer with available credit has no idle cap.
		deadline := time.NewTimer(30 * time.Second)
		for {
			p.mu.Lock()
			credit := s.sendCredit
			p.mu.Unlock()
			if credit > 0 {
				break
			}
			select {
			case <-s.ctx.Done():
				deadline.Stop()
				return managedCanceled
			case <-deadline.C:
				return managedDeadline
			case <-s.creditWake:
			}
		}
		deadline.Stop()
		p.mu.Lock()
		count := min(len(buf), s.sendCredit)
		p.mu.Unlock()
		n, err := remote.Read(buf[:count])
		if n > 0 {
			if s.ctx.Err() != nil {
				return managedCanceled
			}
			if !s.validate(remote) {
				return managedPeerChanged
			}
			p.mu.Lock()
			s.sendCredit -= n
			p.mu.Unlock()
			if p.send(homeFrameData, s.id, buf[:n]) != nil {
				return managedUnavailable
			}
		}
		if err != nil {
			if s.ctx.Err() != nil {
				return managedCanceled
			}
			if errors.Is(err, io.EOF) {
				return 0
			}
			return managedUnavailable
		}
	}
}
