import json
import streamlit.components.v1 as components

# Original HoneyGuard core: a particle sphere inside 100 revolving lines. Only the outer wave moves: gently at rest, strongly while Aegis speaks.
VIZ = r"""
(function () {
  var cv = document.createElement("canvas");
  cv.id = "hg-orb2";
  cv.style.cssText = "position:fixed;inset:0;width:100vw;height:100vh;z-index:-1;pointer-events:none";
  document.body.appendChild(cv);
  var old = document.getElementById("hg-bg"); if (old) old.remove();
  var c = cv.getContext("2d"), W, H, E = 0, T = 0, S = 0, last = 0;
  function size() { W = cv.width = innerWidth; H = cv.height = innerHeight; }
  addEventListener("resize", size); size();
  function sky() {
    var g = c.createLinearGradient(0, 0, 0, H);
    [[0, "#05061a"], [0.35, "#1c1448"], [0.62, "#12456b"], [0.85, "#0b6b66"], [1, "#17c46a"]].forEach(function (s) { g.addColorStop(s[0], s[1]); });
    c.fillStyle = g; c.fillRect(0, 0, W, H);
    for (var i = 0; i < 90; i++) {
      var x = (i * 137.5) % W, top = H * (0.35 + 0.18 * Math.sin(i * 0.37));
      var r = c.createLinearGradient(0, top, 0, H);
      r.addColorStop(0, "rgba(120,255,220,0)"); r.addColorStop(0.7, "rgba(90,255,190,0.05)"); r.addColorStop(1, "rgba(61,255,160,0)");
      c.fillStyle = r; c.fillRect(x, top, 8 + (i % 5) * 4, H - top);
      c.fillStyle = "rgba(230,240,255,0.5)"; c.fillRect((i * 97.3) % W, (i * 53.9) % (H * 0.5), 1.2, 1.2);
    }
  }
  function draw(now) {
    requestAnimationFrame(draw);
    if (now - last < 33) return;
    last = now;
    var talking = (window.__hgOrb || {}).state === "speaking";
    E += ((talking ? 1 : 0) - E) * 0.12;
    T += 0.025 + 0.11 * E;                          // gentle when silent, fast while Aegis speaks
    sky();
    var cx = W / 2, cy = H / 2, R = Math.min(W, H) * 0.15;
    var halo = c.createRadialGradient(cx, cy, R, cx, cy, R * 3);
    halo.addColorStop(0, "rgba(5,8,30,0.75)"); halo.addColorStop(1, "rgba(5,8,30,0)");
    c.fillStyle = halo; c.fillRect(0, 0, W, H);

    var col = c.createLinearGradient(cx - R * 2.6, cy + R * 2, cx + R * 2.6, cy - R * 2);
    col.addColorStop(0, "#3dffa0"); col.addColorStop(0.5, "#4fd8ff"); col.addColorStop(1, "#a36bff");

    // outer wave: interwoven strands that form one flowing ribbon
    c.strokeStyle = c.fillStyle = col; c.lineWidth = 1;
    for (var k = 0; k < 18; k++) {
      var p = k / 18 * 6.283;
      c.globalAlpha = 0.38; c.beginPath();
      for (var j = 0; j <= 240; j++) {
        var a = j / 240 * 6.283;
        var w = Math.sin(a * 4 + T + p * 0.35) * 0.09 + Math.sin(a * 7 - T * 1.4 + p) * 0.055 + Math.sin(a * 11 + T * 2 + p * 2) * 0.025;
        var r = R * (2.15 + w * (0.8 + 1.4 * E) + (k - 9) * 0.008);
        var x = cx + r * Math.cos(a), y = cy + r * Math.sin(a);
        c[j ? "lineTo" : "moveTo"](x, y);
        if ((j + k * 5) % 9 === 0) { c.globalAlpha = 0.8; c.fillRect(x + Math.sin(j * k) * 5, y + Math.cos(j + k) * 5, 1.4, 1.4); c.globalAlpha = 0.38; }
      }
      c.stroke();
    }
    c.globalAlpha = 1;

    // layer 2: 100 packed lines revolving around the centre
    S += 0.006 + 0.03 * E;
    c.lineWidth = 0.7;
    for (var n = 0; n < 100; n++) {
      var rr = R * (1.22 + n * 0.0053), start = S * (1 + (n % 7) * 0.08) + n * 0.19;
      c.globalAlpha = 0.18 + 0.5 * Math.abs(Math.sin(n * 0.31));
      c.beginPath();
      c.ellipse(cx, cy, rr * 1.018, rr * 0.982, S * 0.6 + n * 0.045, start, start + 3.6 + Math.sin(n) * 1.2);
      c.stroke();
    }

    // centre: a turning sphere made of particles
    for (var i = 0; i < 2600; i++) {
      var y0 = 1 - 2 * (i + 0.5) / 2600, ring = Math.sqrt(1 - y0 * y0), a0 = i * 2.39996 + S * 1.6;
      var x0 = Math.cos(a0) * ring, z = Math.sin(a0) * ring;
      var puff = 1 + Math.sin(i * 12.9898) * 0.04 + E * 0.09 * Math.sin(i * 7.13 + T * 4);
      var d = z > 0 ? 2 : 1.3;
      c.globalAlpha = 0.3 + 0.65 * (z + 1) / 2;
      c.fillRect(cx + x0 * R * puff, cy + y0 * R * puff, d, d);
    }
    c.globalAlpha = 1;
  }
  requestAnimationFrame(draw);
})();
"""


def aegis_background():
    code = json.dumps(VIZ).replace("</", "<\\/")
    components.html(
        "<script>(function(){var P=window.parent;if(P.document.getElementById('hg-orb2'))return;"
        "var s=P.document.createElement('script');s.textContent=" + code + ";P.document.head.appendChild(s);})();</script>",
        height=0)