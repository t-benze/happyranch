// GTK 3 Broadway wire-state observer; no browser, pixel decoder or product oracle.
import { writeFileSync, renameSync } from 'node:fs';
import { connect } from 'node:net';
import { createHash, randomBytes } from 'node:crypto';

const [url, output] = process.argv.slice(2);
if (!url?.startsWith('ws://127.0.0.1:') || !output) {
  throw new Error('usage: node broadway_state.mjs ws://127.0.0.1:PORT/socket STATE');
}
const surfaces = new Map();
let serial = 0;
let messages = 0;
let error = null;
// This Broadway build requires conventional HTTP header casing. Node's native
// WebSocket sends lowercase headers, which this server refuses. Keep the wire
// exchange local, bounded and uncompressed; unsupported fragmentation fails.
const endpoint = new URL(url);
if (endpoint.hostname !== '127.0.0.1' || endpoint.pathname !== '/socket') {
  throw new Error('only the private loopback Broadway socket is allowed');
}
const key = randomBytes(16).toString('base64');
const expected = createHash('sha1').update(key + '258EAFA5-E914-47DA-95CA-C5AB0DC85B11').digest('base64');
const socket = connect(Number(endpoint.port), '127.0.0.1');
let pending = Buffer.alloc(0);
const ws = {
  readyState: 0,
  send(data) { frame(2, Buffer.from(data)); },
  close() { if (this.readyState === 1) frame(8, Buffer.from([3, 232])); socket.end(); },
};
function frame(opcode, data) {
  if (data.length > 65535) throw new Error('client frame too large');
  const mask = randomBytes(4);
  const head = Buffer.alloc(data.length < 126 ? 2 : 4);
  head[0] = 0x80 | opcode;
  head[1] = 0x80 | (data.length < 126 ? data.length : 126);
  if (data.length >= 126) head.writeUInt16BE(data.length, 2);
  const masked = Buffer.from(data);
  for (let i = 0; i < masked.length; i++) masked[i] ^= mask[i % 4];
  socket.write(Buffer.concat([head, mask, masked]));
}
socket.on('connect', () => socket.write(
  `GET /socket HTTP/1.1\r\nHost: ${endpoint.host}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n` +
  `Sec-WebSocket-Key: ${key}\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Protocol: broadway\r\n\r\n`));
socket.on('data', chunk => {
  try {
    pending = Buffer.concat([pending, chunk]);
    if (pending.length > 32 * 1024 * 1024) throw new Error('Broadway frame exceeds 32 MiB');
    if (ws.readyState === 0) {
      const end = pending.indexOf('\r\n\r\n');
      if (end < 0) { if (pending.length > 16384) throw new Error('upgrade header too large'); return; }
      const lines = pending.subarray(0, end).toString('ascii').split('\r\n');
      const headers = new Map(lines.slice(1).map(line => {
        const split = line.indexOf(':'); return [line.slice(0, split).toLowerCase(), line.slice(split + 1).trim()];
      }));
      if (!lines[0].startsWith('HTTP/1.1 101 ') || headers.get('sec-websocket-accept') !== expected ||
          headers.get('sec-websocket-protocol') !== 'broadway') throw new Error('Broadway upgrade refused');
      pending = pending.subarray(end + 4); ws.readyState = 1; ws.onopen();
    }
    while (pending.length >= 2) {
      if (!(pending[0] & 0x80) || pending[0] & 0x70 || pending[1] & 0x80) {
        throw new Error('unsupported fragmented, compressed or masked server frame');
      }
      const opcode = pending[0] & 15;
      let size = pending[1] & 127, offset = 2;
      if (size === 126) { if (pending.length < 4) return; size = pending.readUInt16BE(2); offset = 4; }
      if (size === 127) {
        if (pending.length < 10) return;
        const length = pending.readBigUInt64BE(2);
        if (length > 32n * 1024n * 1024n) throw new Error('Broadway frame exceeds 32 MiB');
        size = Number(length); offset = 10;
      }
      if (pending.length < offset + size) return;
      const payload = pending.subarray(offset, offset + size);
      pending = pending.subarray(offset + size);
      if (opcode === 8) { socket.end(); return; }
      if (opcode === 9) { frame(10, payload); continue; }
      if (opcode !== 2) throw new Error('unsupported Broadway frame opcode');
      ws.onmessage({ data: payload.buffer.slice(payload.byteOffset, payload.byteOffset + payload.length) });
    }
  } catch (exc) { ws.onerror({ error: exc }); socket.destroy(); }
});
socket.on('error', exc => ws.onerror({ error: exc }));
socket.on('close', () => { ws.readyState = 3; ws.onclose(); });
function input(command, args) {
  const values = [command.charCodeAt(0), serial, 0, ...args];
  const buffer = new ArrayBuffer(values.length * 4);
  const view = new DataView(buffer);
  values.forEach((value, i) => view.setInt32(i * 4, value, false));
  ws.send(buffer);
}
function save() {
  writeFileSync(output + '.pending', JSON.stringify({
    connected: ws.readyState === 1, messages, error,
    surfaces: [...surfaces.values()],
  }, null, 2) + '\n');
  renameSync(output + '.pending', output);
}
ws.onopen = () => { input('d', [1440, 900]); save(); };
ws.onerror = (event) => {
  error = 'websocket error: ' + String(event.error?.message ?? event.message ?? 'unknown');
  save(); process.exitCode = 1;
};
ws.onclose = () => { save(); process.exit(process.exitCode ?? 0); };
ws.onmessage = ({ data }) => {
  try {
    const view = new DataView(data);
    let pos = 0;
    function take(n) {
      if (pos + n > view.byteLength) throw new Error('truncated Broadway command');
      const start = pos; pos += n; return start;
    }
    const u8 = () => view.getUint8(take(1));
    const u16 = () => view.getUint16(take(2), true);
    const i16 = () => view.getInt16(take(2), true);
    const u32 = () => view.getUint32(take(4), true);
    while (pos < view.byteLength) {
      const command = String.fromCharCode(u8());
      serial = u32();
      let id, surface;
      switch (command) {
        case 's': {
          id = u16();
          surface = { id, x: i16(), y: i16(), width: u16(), height: u16(),
            temporary: Boolean(u8()), visible: false, paint_buffers: 0, paint_bytes: 0 };
          surfaces.set(id, surface);
          input('w', [id, surface.x, surface.y, surface.width, surface.height]);
          break;
        }
        case 'S': surfaces.get(u16()).visible = true; break;
        case 'H': surfaces.get(u16()).visible = false; break;
        case 'd': surfaces.delete(u16()); break;
        case 'p': u16(); u16(); break;
        case 'r': case 'R': case 'k': u16(); break;
        case 'm': {
          id = u16(); const flags = u8(); surface = surfaces.get(id);
          if (flags & 1) { surface.x = i16(); surface.y = i16(); }
          if (flags & 2) { surface.width = u16(); surface.height = u16(); }
          input('w', [id, surface.x, surface.y, surface.width, surface.height]);
          break;
        }
        case 'b': {
          id = u16(); u16(); u16(); const bytes = u32(); take(bytes);
          surface = surfaces.get(id); surface.paint_buffers++; surface.paint_bytes += bytes;
          break;
        }
        case 'g': u16(); u8(); input('g', []); break;
        case 'u': input('u', []); break;
        case 'D': throw new Error('Broadway disconnected the display');
        default: throw new Error('unsupported Broadway opcode ' + command);
      }
    }
    messages++; save();
  } catch (exc) {
    error = String(exc.message); save(); ws.close(); process.exitCode = 1;
  }
};
process.on('SIGTERM', () => { save(); ws.close(); });
