"use strict";
const fs = require("fs"),
  vm = require("vm"),
  assert = require("assert"),
  EventEmitter = require("events");
const payload = fs.readFileSync(require.resolve("../app/payload/earc_192k.js"), "utf8");
const source = payload.slice(payload.indexOf("var GX_KERNEL"), payload.indexOf("function syncAvrFlag("));

function context() {
  return { path: require("path"), RUN_PRIMARY: "/run/earc-192k" };
}
const log =
  "[10.2] hdmi20 HDMI21_HAL_Rx_Get_AudioType  829: HDMI[0] byte0[aud:4, link:0], pc[aud:fefe, link:411], dvi[0] HBR[0]";
const gap = "HDMIConnected=1\nSamplingRate=192000\nN=24576\nAudioData=0\nCodec=NO_AUDIO";
let tests = 0;

function test(name, fn) {
  fn();
  console.log(++tests, name);
}

function setup() {
  const ctx = {
    ...context(),
    __filename: "test",
    os: { release: () => ctx.GX_KERNEL },
    now: 100,
    monoMs: () => ctx.now,
    readDriverEarcOn: () => true,
    raw: gap,
    route: true,
    tag: true,
    count: "10",
    owner: null,
    val: [0, 0, 0, 0],
    module: true,
    bufFrom: Buffer.from,
    crypto: require("crypto"),
    cp: { fork: () => ctx.kid },
    fs: {
      unlinkSync: () => {
        ctx.owner = null;
      }
    },
    kid: Object.assign(new EventEmitter(), { connected: true, send: () => {} }),
    writeNewFileExclusiveSync: (_, b) => {
      assert(!ctx.owner);
      ctx.owner = b;
    },
    atomicWriteBytes: (_, b) => {
      ctx.owner = b;
    }
  };
  vm.runInNewContext(source, ctx);
  Object.assign(ctx, {
    gxRead: f => (f === ctx.GX_OWNER ? ctx.owner : ctx.raw),
    gxVerified: () => true,
    gxRoute: () => ctx.route,
    gxLine: () => 0,
    gxValues: () => ctx.val,
    gxControl: (i, v) => {
      ctx.val[i === 30 ? 3 : i === 34 ? 2 : 1] = v;
    },
    gxProbe: () => ctx.tag,
    gxLiveCounter: () => ctx.count,
    avrModuleLoaded: () => ctx.module
  });
  ctx.tick = (n = 250, ok = true, r = true) => {
    ctx.now += n;
    ctx.gxTick({ avrFixEnabled: ok }, ".", r);
  };
  ctx.start = () => {
    ctx.tick();
    ctx.kid.emit("message", "ready");
    ctx.tick();
  };
  ctx.live = () => {
    ctx.start();
    assert.deepEqual(ctx.val, [0, 2, 2, 8]);
    ctx.raw = gap.replace("NO_AUDIO", "PCM").replace("Data=0", "Data=1");
    ctx.tick(1050);
  };
  ctx.check = () => {
    assert.deepEqual(ctx.val, [0, 0, 0, 0]);
    assert(!ctx.owner);
  };
  return ctx;
}

test("fresh exact link", () => assert(setup().gxMatch(log + "\n" + log, 10, 0)));

for (const v of ["link:16", "link:0", "link:311", "link:4110"])
  test("reject " + v, () => assert(!setup().gxMatch(log + "\n" + log.replace("link:411", v), 10, 0)));

test("reject stale", () => assert(!setup().gxMatch(log + "\n" + log, 11, 0)));

for (const codec of ["PCM", "MAT", "UNKNOWN_AC3", "UNKNOWN_EAC3", "UNKNOWN_DTS_HD"])
  test("ignore " + codec, () => {
    const ctx = setup();
    ctx.raw = gap.replace("NO_AUDIO", codec);
    ctx.start();
    ctx.check();
  });

for (const k of ["route", "tag"])
  test("reject " + k, () => {
    const ctx = setup();
    ctx[k] = false;
    ctx.start();
    ctx.check();
  });

test("do not own external changes", () => {
  const ctx = setup();
  ctx.val[1] = 3;
  ctx.start();
  assert.equal(ctx.val[1], 3);
  assert(!ctx.owner);
});

for (const k of [
  "disabled",
  "lost route",
  "exit",
  "stall",
  "rate",
  "not ready",
  "missing helper",
  "read error"
])
  test("restore on " + k, () => {
    const ctx = setup();
    ctx.live();
    if (k === "disabled") ctx.tick(100, false);
    if (k === "lost route") {
      ctx.route = false;
      ctx.tick(1100);
    }
    if (k === "exit") ctx.kid.emit("exit");
    if (k === "stall") ctx.tick(1050);
    if (k === "rate") {
      ctx.raw = ctx.raw.replace("192000", "48000");
      ctx.tick();
    }
    if (k === "not ready") ctx.tick(100, true, false);
    if (k === "missing helper") {
      ctx.module = false;
      ctx.count = "12";
      ctx.tick(3800);
    }
    if (k === "read error") {
      ctx.gxLiveCounter = () => {
        throw Error();
      };
      ctx.tick();
    }
    ctx.check();
  });

test("continuous ES flow", () => {
  const ctx = setup();
  ctx.live();
  for (let i = 0; i < 300; i++) {
    ctx.count = String(i + 11);
    ctx.tick();
  }
  assert.deepEqual(ctx.val, [0, 2, 2, 8]);
});

test("dead watcher timeout", () => {
  const ctx = setup();
  ctx.live();
  let cb;
  ctx.process = Object.assign(new EventEmitter(), { send: () => {}, exit: () => {} });
  ctx.setInterval = f => {
    cb = f;
  };
  ctx.gxGuard(ctx.gx.guard.id);
  ctx.now += 2500;
  cb();
  ctx.check();
});

test("unexpected external value preserved", () => {
  const ctx = setup();
  ctx.live();
  ctx.val[2] = 1;
  ctx.tick();
  assert.deepEqual(ctx.val, [0, 0, 1, 0]);
});

for (const mode of ["stalled", "route", "limit", "disconnect", "healthy"])
  test("topology " + mode, () => {
    const ctx = setup();
    ctx.live();
    let cb;
    ctx.process = Object.assign(new EventEmitter(), { send: () => {}, exit: () => {} });
    ctx.setInterval = f => {
      cb = f;
    };
    let id = ctx.gx.guard.id;
    ctx.gxGuard(id);
    ctx.process.emit("message", "topology");
    ctx.now += 950;
    cb();
    if (mode === "route") ctx.route = false;
    if (mode !== "stalled") ctx.count = "25";
    if (mode === "disconnect") ctx.process.emit("disconnect");
    ctx.now += mode === "limit" ? 6000 : 700;
    cb();
    if (mode === "healthy") {
      assert.deepEqual(ctx.val, [0, 2, 2, 8]);
      ctx.process.emit("message", id);
      ctx.now += 2450;
      cb();
    }
    ctx.check();
  });

test("slow startup without changes", () => {
  const ctx = setup();
  ctx.tick();
  ctx.tick(2000);
  assert.deepEqual(ctx.val, [0, 0, 0, 0]);
  ctx.tick(4000);
  ctx.check();
});

test("watcher dispatches the lease child", () => {
  assert(payload.includes("gxGuard(process.argv[3])"));
  assert(payload.includes("gxTick(cfgTick, scriptDir, lastEarcReady)"));
});

test("seek restarts verification", () => {
  const ctx = setup();
  ctx.live();
  ctx.count = "1";
  ctx.tick();
  ctx.check();
});
const baseRows = [1, 2, 3, 4].map(label => ({ label, index: 4 - label, connected: true, ready: true }));

for (const label of [1, 3, 4]) {
  test("mapping " + label, () => {
    let ctx = setup(),
      port = ctx.gxMap(label, 2, baseRows);
    assert.equal(port.index, 4 - label);
    let row = log.replace("HDMI[0]", "HDMI[" + port.index + "]");
    assert(ctx.gxMatch(row + "\n" + row, 10, port.index));
    assert(!ctx.gxMatch(row + "\n" + row, 10, (port.index + 1) % 4));
  });
}

for (const [what, rows] of [
  ["missing", []],
  ["duplicate", baseRows.concat(baseRows)],
  ["down", [{ label: 1, index: 3, connected: false, ready: true }]],
  ["ambiguous", baseRows.concat([{ label: 7, index: 3 }])]
])
  test(what, () => assert.strictEqual(setup().gxMap(1, 2, rows), null));

test("ARC excluded", () => assert.strictEqual(setup().gxMap(2, 2, baseRows), null));

test("channel override collision", () => {
  const ctx = setup();
  ctx.val[3] = 2;
  ctx.start();
  assert.deepEqual(ctx.val, [0, 0, 0, 2]);
  assert(!ctx.owner);
});

test("channel override changed externally", () => {
  const ctx = setup();
  ctx.live();
  ctx.val[3] = 6;
  ctx.tick();
  assert.deepEqual(ctx.val, [0, 0, 0, 6]);
});

for (const i of [30, 28, 34])
  test("fail writing " + i, () => {
    let ctx = setup(),
      write = ctx.gxControl;
    ctx.gxControl = (a, v) => {
      if (a === i && v) throw Error();
      write(a, v);
    };
    ctx.start();
    ctx.check();
  });

for (const n of [1, 2, 3, 4, 6, 8, 80])
  test("decoder channel count " + n, () => {
    const ctx = context();
    vm.runInNewContext(source, ctx);
    ctx.gx.port = { index: 3 };
    ctx.gxInput = () =>
      "= State : 2\n= Number of Channels : " +
      n +
      "\n= Hdmi mode : 4\n= Hdmi Port No. : 3\n= inbyte/outbyte (Only ES) : 415/45";
    ctx.gxRead = () => "= channel : 8";
    assert.strictEqual(ctx.gxLiveCounter(), n === 8 ? "45" : null);
    ctx.gxRead = () => "= channel : 2";
    assert.strictEqual(ctx.gxLiveCounter(), null);
    ctx.gx.port.index = 0;
    assert(!ctx.gxInputOk(ctx.gxInput(), ctx.gx.port));
  });

test("bundled helper matches the verified GX build", () => {
  const ctx = context();
  vm.runInNewContext(source, ctx);
  const file = require.resolve("../app/payload/earc_avr_flag_" + ctx.GX_KERNEL + ".ko");
  const digest = require("crypto").createHash("sha256").update(fs.readFileSync(file)).digest("hex");
  assert.strictEqual(ctx.GX_MODULE_SHA256, digest);
});

test("other kernels never touch GX controls", () => {
  const ctx = setup();
  ctx.os.release = () => "4.4.84-229.kcl4tv.6";
  ctx.tick();
  ctx.check();
});

test("a different input cannot inherit an active route", () => {
  const ctx = context();
  vm.runInNewContext(source, ctx);
  ctx.gxPorts = () => baseRows;
  ctx.loadConfig = () => ({ cachedArcPort: 2 });
  const dimension = { input: "hdmi4" };
  const settings = {
    inputAudioFormatHDMI4: "bitstream",
    inputAudioFormatHDMI1: "bitstream",
    soundOutputDigital: "passThrough",
    eArcSupport: "on",
    soundOutput: "external_arc"
  };
  ctx.lunaCall = () => ({ returnValue: true, dimension, settings });
  assert(ctx.gxRoute());
  dimension.input = "hdmi1";
  assert(!ctx.gxRoute());
});
