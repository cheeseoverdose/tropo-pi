// pi_link.js - the Codeplug Editor's link to the radio when the Pi serves it (radio_panel.py puts this script on the
// editor's page): the Pi's programming cable as a byte stream over HTTP, so the editor needs no Web Serial and runs
// in Safari on a phone. It is the stream the editor's SerialStream is (buf, clear, take, write, close, lost):
// /api/link/open stops the Pi's bridge and opens the cable, /api/link/tx sends bytes, and a poll of /api/link/rx that
// always waits on the Pi brings what the radio sends as it comes. The Pi lets the cable go back to its bridge after a
// minute and a half without a request, or when this page closes; the editor then connects again by itself.
"use strict";
(() => {
	const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
	const lostError = () => new DOMException("The connection to the radio through the Pi was lost.", "NetworkError");

	class PiStream {
		constructor(sid) {
			this.sid = sid;
			this.buf = new Uint8Array(0);
			this.at = 0;			// the offset in the radio's stream the next poll asks from
			this.closed = false;
			this.lost = false;
			this.pumping = this.pump();
		}

		static async open() {
			const r = await fetch("/api/link/open", { method: "POST", cache: "no-store", headers: { "X-Tramper": "1" } });
			const j = await r.json().catch(() => ({}));
			if (!r.ok || !j.ok) throw new Error(j.error || `the Pi answered ${r.status}`);
			const s = new PiStream(j.session);
			PiStream.current = s;
			return s;
		}

		async pump() {
			let fails = 0;
			while (!this.closed) {
				try {
					const r = await fetch(`/api/link/rx?s=${this.sid}&at=${this.at}&wait=20`, { cache: "no-store" });
					if (r.status === 410) break;		// the Pi closed the link (idle, another page, the cable gone)
					if (!r.ok) throw new Error(`HTTP ${r.status}`);
					const data = new Uint8Array(await r.arrayBuffer());
					const top = Number(r.headers.get("X-Link-At"));
					if (data.length) {
						const out = new Uint8Array(this.buf.length + data.length);
						out.set(this.buf);
						out.set(data, this.buf.length);
						this.buf = out;
					}
					if (Number.isFinite(top)) this.at = top;
					fails = 0;
				} catch (e) {
					if (this.closed) break;
					if (++fails >= 6) break;		// the phone left the Pi's Wi-Fi
					await sleep(400 * fails);
				}
			}
			if (!this.closed) this.lost = true;
		}

		clear() { this.buf = new Uint8Array(0); }

		take(n) {
			const out = this.buf.slice(0, n);
			this.buf = this.buf.slice(n);
			return out;
		}

		async write(data) {
			if (this.lost || this.closed) throw lostError();
			let r;
			try {
				r = await fetch(`/api/link/tx?s=${this.sid}`, {
					method: "POST", body: data, cache: "no-store",
					headers: { "Content-Type": "application/octet-stream", "X-Tramper": "1" },
				});
			} catch (e) {
				throw lostError();
			}
			if (r.status === 410) {
				this.lost = true;
				throw lostError();
			}
			if (!r.ok) throw new Error(`the Pi answered ${r.status}`);
		}

		async close() {
			if (this.closed) return;
			this.closed = true;
			try {
				await fetch(`/api/link/close?s=${this.sid}`, { method: "POST", keepalive: true });
			} catch (e) { /* the Pi lets it go by itself */ }
		}
	}

	// The page closing gives the cable back to the bridge at once
	addEventListener("pagehide", () => {
		const s = PiStream.current;
		if (s && !s.closed && !s.lost) navigator.sendBeacon?.(`/api/link/close?s=${s.sid}`);
	});

	globalThis.RFOUNDRY_HOST_LINK = { name: "Kerchunk", open: () => PiStream.open() };
})();
