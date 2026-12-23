(() => {
  const tokenMeta = document.querySelector('meta[name="lyra-token"]');
  const TOKEN = tokenMeta ? tokenMeta.getAttribute("content") || "" : "";

  const STATE_PALETTES = {
    idle: {
      cyan: [168, 85, 247],     // #A855F7 (purple primary)
      blue: [236, 72, 153],     // #EC4899 (pink accent)
      white: [253, 244, 255],   // #FDF4FF (lavender-white)
      speed: 0.55,
      pulseRate: 0.015,
      connectDist: 0.72,
    },
    listening: {
      cyan: [192, 132, 252],    // #C084FC (orchid)
      blue: [244, 114, 182],    // #F472B6 (bright pink)
      white: [255, 255, 255],   // #FFFFFF
      speed: 1.05,
      pulseRate: 0.036,
      connectDist: 0.80,
    },
    thinking: {
      cyan: [147, 51, 234],     // #9333EA (deep amethyst)
      blue: [232, 121, 249],    // #E879F9 (neon fuchsia)
      white: [250, 232, 255],   // #FAE8FF
      speed: 1.45,
      pulseRate: 0.065,
      connectDist: 0.86,
    },
    speaking: {
      cyan: [217, 70, 239],     // #D946EF (radiant magenta)
      blue: [251, 113, 133],    // #FB7185 (sakura rose)
      white: [255, 255, 255],   // #FFFFFF
      speed: 1.15,
      pulseRate: 0.045,
      connectDist: 0.82,
    },
    agy: {
      cyan: [192, 132, 252],    // #C084FC (purple)
      blue: [245, 158, 11],     // #F59E0B (solar gold highlight)
      white: [254, 243, 199],   // #FEF3C7
      speed: 1.65,
      pulseRate: 0.075,
      connectDist: 0.88,
    },
    permission: {
      cyan: [251, 113, 133],    // #FB7185 (coral pink)
      blue: [192, 132, 252],    // #C084FC (lavender)
      white: [255, 241, 242],   // #FFF1F2
      speed: 0.8,
      pulseRate: 0.025,
      connectDist: 0.75,
    },
    error: {
      cyan: [244, 63, 94],      // #F43F5E (crimson rose)
      blue: [168, 85, 247],     // #A855F7 (purple)
      white: [255, 228, 230],   // #FFE4E6
      speed: 0.7,
      pulseRate: 0.02,
      connectDist: 0.68,
    },
  };

  function lerp(a, b, t) {
    return a + (b - a) * t;
  }

  function lerpRgb(c1, c2, t) {
    return [lerp(c1[0], c2[0], t), lerp(c1[1], c2[1], t), lerp(c1[2], c2[2], t)];
  }

  function rgba(rgb, alpha) {
    return `rgba(${Math.round(rgb[0])}, ${Math.round(rgb[1])}, ${Math.round(rgb[2])}, ${Math.max(
      0,
      Math.min(1, alpha)
    )})`;
  }

  function seededRandom(seed) {
    let s = seed % 2147483647;
    if (s <= 0) s += 2147483646;
    return () => {
      s = (s * 16807) % 2147483647;
      return (s - 1) / 2147483646;
    };
  }

  class OrbVisualizer {
    constructor(canvas) {
      this.canvas = canvas;
      this.ctx = canvas.getContext("2d");
      this.state = "idle";
      this.targetLevel = 0;
      this.level = 0;
      this.time = 0;

      this.cyan = [...STATE_PALETTES.idle.cyan];
      this.blue = [...STATE_PALETTES.idle.blue];
      this.white = [...STATE_PALETTES.idle.white];

      this.nodes = this._buildNeuralNodes(54);
      this.signals = [];
      this.lastTs = performance.now();

      this.resize();
      new ResizeObserver(() => this.resize()).observe(this.canvas);
      requestAnimationFrame((ts) => this.draw(ts));
    }

    _buildNeuralNodes(count) {
      const rand = seededRandom(4271);
      const nodes = [];
      const goldenAngle = Math.PI * (3 - Math.sqrt(5));
      for (let i = 0; i < count; i++) {
        const y = 1 - (i / (count - 1)) * 2;
        const radiusAtY = Math.sqrt(Math.max(0, 1 - y * y));
        const theta = goldenAngle * i + (rand() - 0.5) * 0.45;
        const shellPick = i % 3;
        const shellR = shellPick === 0 ? 0.56 : shellPick === 1 ? 0.80 : 1.02;
        const r = shellR + (rand() - 0.5) * 0.14;

        nodes.push({
          bx: Math.cos(theta) * radiusAtY * r,
          by: y * r,
          bz: Math.sin(theta) * radiusAtY * r,
          fx: 0.43 + rand() * 0.55,
          fy: 0.37 + rand() * 0.55,
          fz: 0.31 + rand() * 0.55,
          px: rand() * Math.PI * 2,
          py: rand() * Math.PI * 2,
          pz: rand() * Math.PI * 2,
          energy: rand() * 0.4,
          size: 1.4 + rand() * 1.6,
          tone: rand(),
        });
      }
      return nodes;
    }

    resize() {
      const dpr = window.devicePixelRatio || 1;
      const rect = this.canvas.getBoundingClientRect();
      const w = Math.max(80, Math.round(rect.width * dpr));
      const h = Math.max(80, Math.round(rect.height * dpr));
      if (this.canvas.width !== w || this.canvas.height !== h) {
        this.canvas.width = w;
        this.canvas.height = h;
      }
    }

    setState(state) {
      if (STATE_PALETTES[state]) {
        this.state = state;
      }
    }

    setLevel(level) {
      this.targetLevel = Math.max(0, Math.min(1, Number(level) || 0));
    }

    draw(now) {
      const dt = Math.min(0.05, (now - this.lastTs) / 1000);
      this.lastTs = now;

      const pal = STATE_PALETTES[this.state] || STATE_PALETTES.idle;
      this.cyan = lerpRgb(this.cyan, pal.cyan, 0.08);
      this.blue = lerpRgb(this.blue, pal.blue, 0.08);
      this.white = lerpRgb(this.white, pal.white, 0.08);
      this.level = lerp(this.level, this.targetLevel, 0.22);

      this.time += dt * pal.speed * (1 + this.level * 1.45);

      const ctx = this.ctx;
      const w = this.canvas.width;
      const h = this.canvas.height;
      const cx = w / 2;
      const cy = h / 2;
      const dpr = window.devicePixelRatio || 1;
      const scale = Math.min(w, h) * 0.295;
      const sizeFactor = Math.max(0.45, Math.min(1.0, Math.min(w, h) / (260 * dpr)));

      ctx.clearRect(0, 0, w, h);
      ctx.save();

      const yaw = Math.sin(this.time * 0.29) * 0.9 + Math.cos(this.time * 0.13) * 0.45;
      const pitch = Math.cos(this.time * 0.23) * 0.48 + Math.sin(this.time * 0.11) * 0.25;
      const cosY = Math.cos(yaw);
      const sinY = Math.sin(yaw);
      const cosP = Math.cos(pitch);
      const sinP = Math.sin(pitch);

      const audioExpand = 1 + this.level * 0.24 + 0.025 * Math.sin(this.time * 1.4);

      const projected = [];
      for (let i = 0; i < this.nodes.length; i++) {
        const n = this.nodes[i];
        const drift = 0.08 + this.level * 0.07;
        const dx = Math.sin(this.time * n.fx + n.px) * drift;
        const dy = Math.cos(this.time * n.fy + n.py) * drift;
        const dz = Math.sin(this.time * n.fz + n.pz) * drift;

        const radialWave = 1 + Math.sin(this.time * 2.1 + n.px) * (0.04 + this.level * 0.12);
        const rx = (n.bx + dx) * audioExpand * radialWave;
        const ry = (n.by + dy) * audioExpand * radialWave;
        const rz = (n.bz + dz) * audioExpand * radialWave;

        const x1 = rx * cosY - rz * sinY;
        const z1 = rx * sinY + rz * cosY;
        const y2 = ry * cosP - z1 * sinP;
        const z2 = ry * sinP + z1 * cosP;

        const depth = (z2 + 1.6) / 3.2;
        const persp = 1 / (1 - z2 * 0.22);

        n.energy = Math.max(0.08, n.energy * (1 - dt * 1.6));

        projected.push({
          idx: i,
          x3: x1,
          y3: y2,
          z3: z2,
          sx: cx + x1 * scale * persp,
          sy: cy + y2 * scale * persp,
          depth: Math.max(0.12, Math.min(1, depth)),
          persp,
          node: n,
        });
      }

      const bloomR = scale * (1.58 + this.level * 0.22);
      const bloom = ctx.createRadialGradient(cx, cy, scale * 0.08, cx, cy, bloomR);
      bloom.addColorStop(0, rgba(this.white, 0.26 + this.level * 0.16));
      bloom.addColorStop(0.28, rgba(this.cyan, 0.24 + this.level * 0.14));
      bloom.addColorStop(0.62, rgba(this.blue, 0.09 + this.level * 0.06));
      bloom.addColorStop(1, "rgba(0, 0, 0, 0)");
      ctx.fillStyle = bloom;
      ctx.beginPath();
      ctx.arc(cx, cy, bloomR, 0, Math.PI * 2);
      ctx.fill();

      ctx.globalCompositeOperation = "lighter";

      const thresholdSq = Math.pow(pal.connectDist + this.level * 0.16, 2);
      const adjacency = new Array(projected.length);
      for (let i = 0; i < projected.length; i++) adjacency[i] = [];

      const cyanDim = [];
      const cyanBright = [];
      const blueDim = [];
      const blueBright = [];

      for (let i = 0; i < projected.length; i++) {
        const a = projected[i];
        let links = 0;
        for (let j = i + 1; j < projected.length; j++) {
          const b = projected[j];
          const dx = a.x3 - b.x3;
          const dy = a.y3 - b.y3;
          const dz = a.z3 - b.z3;
          const distSq = dx * dx + dy * dy + dz * dz;
          if (distSq < thresholdSq) {
            adjacency[i].push(j);
            adjacency[j].push(i);
            const strength = 1 - distSq / thresholdSq;
            const depthAlpha = (a.depth + b.depth) * 0.5;
            const pulseBoost = (a.node.energy + b.node.energy) * 0.35;
            const alpha = (strength * 0.28 + pulseBoost * 0.22) * depthAlpha;
            const isCyan = a.node.tone > 0.55;
            const isBright = alpha > 0.22;

            if (isCyan) {
              (isBright ? cyanBright : cyanDim).push(a.sx, a.sy, b.sx, b.sy);
            } else {
              (isBright ? blueBright : blueDim).push(a.sx, a.sy, b.sx, b.sy);
            }

            links++;
            if (links >= 6) break;
          }
        }
      }

      const drawBatch = (pts, color, alpha, width) => {
        if (!pts.length) return;
        ctx.strokeStyle = rgba(color, alpha);
        ctx.lineWidth = width;
        ctx.beginPath();
        for (let k = 0; k < pts.length; k += 4) {
          ctx.moveTo(pts[k], pts[k + 1]);
          ctx.lineTo(pts[k + 2], pts[k + 3]);
        }
        ctx.stroke();
      };

      const baseLineW = dpr * 0.68 * sizeFactor;
      drawBatch(blueDim, this.blue, 0.14, baseLineW * 0.75);
      drawBatch(blueBright, this.blue, 0.30, baseLineW * 1.15);
      drawBatch(cyanDim, this.cyan, 0.16, baseLineW * 0.80);
      drawBatch(cyanBright, this.cyan, 0.34, baseLineW * 1.25);

      const spawnChance = pal.pulseRate + this.level * 0.11;
      if (this.signals.length < 18 && Math.random() < spawnChance) {
        const startIdx = Math.floor(Math.random() * projected.length);
        const neighbors = adjacency[startIdx];
        if (neighbors && neighbors.length > 0) {
          const endIdx = neighbors[Math.floor(Math.random() * neighbors.length)];
          this.signals.push({
            a: startIdx,
            b: endIdx,
            t: 0,
            speed: 1.5 + Math.random() * 1.8 + this.level * 1.4,
            hops: this.state === "thinking" || this.state === "agy" ? 3 : 2,
          });
          this.nodes[startIdx].energy = 1.0;
        }
      }

      if (this.signals.length) {
        ctx.lineWidth = 1.6 * dpr * 0.65 * sizeFactor;
        for (let s = this.signals.length - 1; s >= 0; s--) {
          const sig = this.signals[s];
          sig.t += dt * sig.speed;
          const pa = projected[sig.a];
          const pb = projected[sig.b];

          if (sig.t >= 1) {
            this.nodes[sig.b].energy = 1.0;
            if (sig.hops > 0 && adjacency[sig.b] && adjacency[sig.b].length > 0) {
              const nextList = adjacency[sig.b];
              const nextTarget = nextList[Math.floor(Math.random() * nextList.length)];
              sig.a = sig.b;
              sig.b = nextTarget;
              sig.t = 0;
              sig.hops--;
            } else {
              this.signals.splice(s, 1);
            }
            continue;
          }

          const sx = lerp(pa.sx, pb.sx, sig.t);
          const sy = lerp(pa.sy, pb.sy, sig.t);
          const tailT = Math.max(0, sig.t - 0.22);
          const tx = lerp(pa.sx, pb.sx, tailT);
          const ty = lerp(pa.sy, pb.sy, tailT);

          ctx.strokeStyle = rgba(this.cyan, 0.58);
          ctx.beginPath();
          ctx.moveTo(tx, ty);
          ctx.lineTo(sx, sy);
          ctx.stroke();

          ctx.fillStyle = rgba(this.white, 0.92);
          ctx.beginPath();
          ctx.arc(sx, sy, 1.8 * dpr * 0.65 * sizeFactor, 0, Math.PI * 2);
          ctx.fill();
        }
      }

      for (let ring = 0; ring < 2; ring++) {
        const pts = 72;
        const baseR = scale * (0.46 + ring * 0.16);
        const waveAmp = 0.04 + this.level * 0.22;
        ctx.beginPath();
        for (let i = 0; i <= pts; i++) {
          const theta = (i / pts) * Math.PI * 2;
          const n =
            Math.sin(theta * 3 + this.time * 2.4 + ring * 2.1) * 0.5 +
            Math.cos(theta * 5 - this.time * 1.7 + ring) * 0.3 +
            Math.sin(theta * 2 + this.time * 0.9) * 0.2;
          const r = baseR * (1 + n * waveAmp);
          const x = cx + Math.cos(theta) * r;
          const y = cy + Math.sin(theta) * r;
          if (i === 0) ctx.moveTo(x, y);
          else ctx.lineTo(x, y);
        }
        ctx.closePath();
        ctx.strokeStyle = rgba(ring === 0 ? this.white : this.cyan, 0.42 - ring * 0.15 + this.level * 0.25);
        ctx.lineWidth = (1.3 - ring * 0.35) * dpr * 0.7 * sizeFactor;
        ctx.stroke();
      }

      projected.sort((a, b) => a.z3 - b.z3);
      for (const p of projected) {
        const glowR = p.node.size * (2.0 + p.node.energy * 2.1) * p.persp * dpr * 0.65 * sizeFactor;
        const baseCol = p.node.energy > 0.5 ? this.white : p.node.tone > 0.45 ? this.cyan : this.blue;
        const alpha = Math.min(1, 0.26 + p.depth * 0.52 + p.node.energy * 0.42);

        ctx.fillStyle = rgba(baseCol, alpha * 0.28);
        ctx.beginPath();
        ctx.arc(p.sx, p.sy, glowR, 0, Math.PI * 2);
        ctx.fill();

        ctx.fillStyle = rgba(this.white, alpha * 0.88);
        ctx.beginPath();
        ctx.arc(p.sx, p.sy, glowR * 0.34, 0, Math.PI * 2);
        ctx.fill();
      }

      const coreR = scale * (0.28 + this.level * 0.08 + 0.015 * Math.sin(this.time * 2.2));
      const coreGrad = ctx.createRadialGradient(cx, cy, coreR * 0.04, cx, cy, coreR);
      coreGrad.addColorStop(0, rgba(this.white, 0.96));
      coreGrad.addColorStop(0.32, rgba(this.cyan, 0.74));
      coreGrad.addColorStop(0.75, rgba(this.blue, 0.28));
      coreGrad.addColorStop(1, "rgba(0, 0, 0, 0)");

      ctx.fillStyle = coreGrad;
      ctx.beginPath();
      ctx.arc(cx, cy, coreR, 0, Math.PI * 2);
      ctx.fill();

      ctx.restore();
      requestAnimationFrame((ts) => this.draw(ts));
    }
  }

  function escapeHtml(text) {
    return text
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;");
  }

  function renderInline(md) {
    let out = escapeHtml(md);
    out = out.replace(/`([^`]+)`/g, "<code>$1</code>");
    out = out.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
    out = out.replace(/\*([^*]+)\*/g, "<em>$1</em>");
    out = out.replace(
      /\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g,
      '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>'
    );
    return out;
  }

  function renderMarkdown(text) {
    const lines = String(text || "").replaceAll("\r\n", "\n").split("\n");
    const html = [];
    let inCode = false;
    let codeLines = [];
    let listTag = null;
    let para = [];

    function flushPara() {
      if (para.length) {
        html.push(`<p>${renderInline(para.join(" "))}</p>`);
        para = [];
      }
    }

    function flushList() {
      if (listTag) {
        html.push(`</${listTag}>`);
        listTag = null;
      }
    }

    for (const line of lines) {
      if (line.trim().startsWith("```")) {
        flushPara();
        flushList();
        if (!inCode) {
          inCode = true;
          codeLines = [];
        } else {
          html.push(`<pre><code>${escapeHtml(codeLines.join("\n"))}</code></pre>`);
          inCode = false;
          codeLines = [];
        }
        continue;
      }
      if (inCode) {
        codeLines.push(line);
        continue;
      }

      const trimmed = line.trim();
      if (!trimmed) {
        flushPara();
        flushList();
        continue;
      }

      const heading = trimmed.match(/^(#{1,3})\s+(.+)$/);
      if (heading) {
        flushPara();
        flushList();
        html.push(`<h3>${renderInline(heading[2])}</h3>`);
        continue;
      }

      const bullet = trimmed.match(/^[-*]\s+(.+)$/);
      if (bullet) {
        flushPara();
        if (listTag !== "ul") {
          flushList();
          listTag = "ul";
          html.push("<ul>");
        }
        html.push(`<li>${renderInline(bullet[1])}</li>`);
        continue;
      }

      const numbered = trimmed.match(/^\d+\.\s+(.+)$/);
      if (numbered) {
        flushPara();
        if (listTag !== "ol") {
          flushList();
          listTag = "ol";
          html.push("<ol>");
        }
        html.push(`<li>${renderInline(numbered[1])}</li>`);
        continue;
      }

      flushList();
      para.push(trimmed);
    }

    if (inCode && codeLines.length) {
      html.push(`<pre><code>${escapeHtml(codeLines.join("\n"))}</code></pre>`);
    }
    flushPara();
    flushList();
    return html.join("");
  }

  const holoShell = document.getElementById("holo-shell");
  const btnDock = document.getElementById("btn-dock");
  const btnClose = document.getElementById("btn-close");
  const orbStage = document.getElementById("orb-stage");
  const orbCanvas = document.getElementById("orb-canvas");
  const orbTrigger = document.getElementById("orb-trigger");
  const orbCaption = document.getElementById("orb-caption");
  const orbSubline = document.getElementById("orb-subline");
  const feedWrap = document.getElementById("feed-wrap");
  const feed = document.getElementById("feed");
  const chatForm = document.getElementById("chat-form");
  const promptInput = document.getElementById("prompt-input");

  const bubblePanel = document.getElementById("bubble-panel");
  const bubbleContext = document.getElementById("bubble-context");
  const bubbleBody = document.getElementById("bubble-body");
  const bubbleForm = document.getElementById("bubble-form");
  const bubbleInput = document.getElementById("bubble-input");
  const btnBubbleMic = document.getElementById("btn-bubble-mic");
  const btnBubbleExpand = document.getElementById("btn-bubble-expand");
  const btnBubbleClose = document.getElementById("btn-bubble-close");

  const orb = new OrbVisualizer(orbCanvas);

  let uiMode = "expanded"; // "expanded" | "orb" | "bubble"
  let currentState = "idle";
  let liveTurnEl = null;
  let liveTraceListEl = null;
  let liveTraceItems = [];
  let settingsCache = { think: false, mute: false, live_active: false };
  let isHovering = false;
  let idleTimer = null;
  let bubbleStatusText = "";
  let latestAssistantMsg = null;
  let activePermissionReq = null;

  function postWindowMessage(payload) {
    try {
      window.webkit?.messageHandlers?.lyraWindow?.postMessage(payload);
    } catch (_) {
      // Ignore outside native WKWebView
    }
  }

  window.__lyraSetDockSide = (side) => {
    document.body.setAttribute("data-dock-side", side === "left" ? "left" : "right");
  };

  function computeBubbleHeight() {
    if (!bubblePanel || bubblePanel.hidden) return 176;
    const bodyHeight = Math.min(220, Math.max(52, bubbleBody.scrollHeight + 4));
    return Math.round(Math.max(138, Math.min(310, bodyHeight + 82)));
  }

  function setMode(nextMode, { activate = nextMode === "expanded", context = null } = {}) {
    uiMode = nextMode;
    document.body.setAttribute("data-mode", nextMode);
    bubblePanel.hidden = nextMode !== "bubble";
    if (context) {
      bubbleContext.textContent = `Lyra · ${context}`;
    } else if (nextMode === "bubble" && !bubbleContext.textContent) {
      bubbleContext.textContent = "Lyra";
    }
    const bh = nextMode === "bubble" ? computeBubbleHeight() : null;
    postWindowMessage({ action: "setMode", mode: nextMode, bubbleHeight: bh, activate });
    resetIdleTimer();
  }

  function syncBubbleSize() {
    if (uiMode !== "bubble") return;
    requestAnimationFrame(() => {
      postWindowMessage({ action: "resizeBubble", height: computeBubbleHeight() });
    });
  }

  function resetIdleTimer() {
    if (idleTimer) {
      clearTimeout(idleTimer);
      idleTimer = null;
    }
    const busy =
      currentState !== "idle" ||
      Boolean(settingsCache.live_active) ||
      isHovering ||
      Boolean(promptInput.value.trim()) ||
      Boolean(bubbleInput.value.trim()) ||
      Boolean(activePermissionReq);

    if (busy) return;

    if (uiMode === "expanded") {
      idleTimer = setTimeout(() => {
        if (uiMode === "expanded" && currentState === "idle" && !settingsCache.live_active && !isHovering) {
          setMode("orb", { activate: false });
        }
      }, 10000);
    } else if (uiMode === "bubble") {
      idleTimer = setTimeout(() => {
        if (uiMode === "bubble" && currentState === "idle" && !settingsCache.live_active && !isHovering) {
          setMode("orb", { activate: false });
        }
      }, 12000);
    }
  }

  document.body.addEventListener("mouseenter", () => {
    isHovering = true;
    resetIdleTimer();
  });

  document.body.addEventListener("mouseleave", () => {
    isHovering = false;
    resetIdleTimer();
  });

  function api(path, method = "GET", body = null) {
    const opts = {
      method,
      headers: { "X-Lyra-Token": TOKEN },
    };
    if (body !== null) {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(body);
    }
    return fetch(path, opts).then((res) => res.json());
  }

  function scrollFeedToBottom() {
    feedWrap.scrollTop = feedWrap.scrollHeight;
  }

  function syncHeroCompact() {
    const hasMessages = feed.children.length > 0;
    feedWrap.hidden = !hasMessages;
    orbStage.classList.toggle("hero", !hasMessages);
    orbStage.classList.toggle("compact", hasMessages);
  }

  function renderBubbleContent() {
    bubbleBody.innerHTML = "";

    if (activePermissionReq) {
      bubbleBody.appendChild(createPermissionNode(activePermissionReq));
    } else if (latestAssistantMsg) {
      if (Array.isArray(latestAssistantMsg.trace) && latestAssistantMsg.trace.length) {
        const list = document.createElement("div");
        list.className = "trace-list";
        for (const item of latestAssistantMsg.trace.slice(-2)) {
          list.appendChild(buildTraceElement(item));
        }
        bubbleBody.appendChild(list);
      }
      const prose = document.createElement("div");
      prose.className = "prose";
      prose.innerHTML = renderMarkdown(latestAssistantMsg.content || "");
      bubbleBody.appendChild(prose);
    } else {
      if (liveTraceItems.length) {
        const list = document.createElement("div");
        list.className = "trace-list";
        for (const item of liveTraceItems.slice(-2)) {
          list.appendChild(buildTraceElement(item));
        }
        bubbleBody.appendChild(list);
      }
      if (bubbleStatusText) {
        const st = document.createElement("div");
        st.className = "bubble-status-line";
        st.textContent = bubbleStatusText;
        bubbleBody.appendChild(st);
      }
    }

    bubbleBody.scrollTop = bubbleBody.scrollHeight;
    syncBubbleSize();
  }

  function applyState(state, label = "", subline = "") {
    currentState = state || "idle";
    document.body.setAttribute("data-state", currentState);
    orb.setState(currentState);

    const activeText = label || (currentState === "idle" ? "" : currentState.toUpperCase());
    if (activeText) {
      orbCaption.textContent = activeText;
      orbCaption.classList.toggle("shimmer", currentState === "thinking" || currentState === "agy");
      orbCaption.hidden = false;
    } else {
      orbCaption.textContent = "";
      orbCaption.hidden = true;
    }

    if (subline) {
      orbSubline.textContent = `└ ${subline}`;
      orbSubline.hidden = false;
    } else {
      orbSubline.textContent = "";
      orbSubline.hidden = true;
    }

    if (currentState !== "idle") {
      bubbleStatusText = subline ? `${activeText} — ${subline}` : activeText;
      if (uiMode === "bubble" && !latestAssistantMsg) {
        renderBubbleContent();
      }
    } else {
      bubbleStatusText = "";
    }

    resetIdleTimer();
  }

  function buildTraceElement(item) {
    const wrap = document.createElement("div");
    wrap.className = "trace-item";

    if (item.kind === "thought") {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "trace-toggle";

      const glyph = document.createElement("span");
      glyph.className = "trace-glyph circle";
      glyph.textContent = "○";

      const txt = document.createElement("span");
      const dur = Number(item.elapsed_s || 0).toFixed(1);
      txt.textContent = item.preview ? `Thought for ${dur}s (${item.preview})` : `Thought for ${dur}s`;

      btn.append(glyph, txt);
      wrap.appendChild(btn);

      if (item.full) {
        const fullBox = document.createElement("div");
        fullBox.className = "trace-full";
        fullBox.hidden = true;
        fullBox.textContent = item.full;
        btn.addEventListener("click", () => {
          fullBox.hidden = !fullBox.hidden;
          syncBubbleSize();
        });
        wrap.appendChild(fullBox);
      }
      return wrap;
    }

    const row = document.createElement("div");
    row.className = "trace-row";

    const glyph = document.createElement("span");
    const ok = item.ok !== false;
    glyph.className = `trace-glyph ${item.accent === "purple" ? "purple" : ok ? "ok" : "fail"}`;
    glyph.textContent = "●";

    const content = document.createElement("span");
    const verb = document.createElement("span");
    verb.className = "trace-verb";
    verb.textContent = item.verb || "Ran";
    content.appendChild(verb);

    if (item.detail) {
      const det = document.createElement("span");
      det.className = "trace-detail";
      det.textContent = ` (${item.detail})`;
      content.appendChild(det);
    }
    if (!ok && item.failed_suffix) {
      const failSpan = document.createElement("span");
      failSpan.className = "trace-detail";
      failSpan.textContent = " failed";
      content.appendChild(failSpan);
    }

    row.append(glyph, content);
    wrap.appendChild(row);
    return wrap;
  }

  function ensureLiveTurn() {
    if (liveTurnEl) return;
    liveTurnEl = document.createElement("div");
    liveTurnEl.className = "turn-assistant";
    liveTraceListEl = document.createElement("div");
    liveTraceListEl.className = "trace-list";
    liveTurnEl.appendChild(liveTraceListEl);
    feed.appendChild(liveTurnEl);
    syncHeroCompact();
    scrollFeedToBottom();
  }

  function appendUserMessage(msg) {
    const el = document.createElement("div");
    el.className = "turn-user";
    el.textContent = msg.content || "";
    feed.appendChild(el);
    latestAssistantMsg = null;
    liveTraceItems = [];
    syncHeroCompact();
    scrollFeedToBottom();
  }

  function appendAssistantMessage(msg, reuseLive = false) {
    let container;
    if (reuseLive && liveTurnEl) {
      container = liveTurnEl;
      liveTurnEl = null;
      liveTraceListEl = null;
    } else {
      container = document.createElement("div");
      container.className = "turn-assistant";
      if (Array.isArray(msg.trace) && msg.trace.length) {
        const list = document.createElement("div");
        list.className = "trace-list";
        for (const item of msg.trace) {
          list.appendChild(buildTraceElement(item));
        }
        container.appendChild(list);
      }
      feed.appendChild(container);
    }

    const prose = document.createElement("div");
    prose.className = "prose";
    prose.innerHTML = renderMarkdown(msg.content || "");
    container.appendChild(prose);

    latestAssistantMsg = msg;
    if (uiMode === "bubble") {
      renderBubbleContent();
    }

    syncHeroCompact();
    scrollFeedToBottom();
    resetIdleTimer();
  }

  function createPermissionNode(req) {
    const card = document.createElement("div");
    card.className = "permission-card";
    card.setAttribute("data-req-id", req.request_id);

    const q = document.createElement("p");
    q.className = "permission-question";
    q.textContent = req.question || "Allow action?";
    card.appendChild(q);

    if (req.detail) {
      const det = document.createElement("pre");
      det.className = "permission-detail";
      det.textContent = req.detail;
      card.appendChild(det);
    }

    const actions = document.createElement("div");
    actions.className = "permission-actions";

    const allowBtn = document.createElement("button");
    allowBtn.type = "button";
    allowBtn.className = "perm-btn primary";
    allowBtn.textContent = "Allow once";
    allowBtn.addEventListener("click", () => {
      api("/api/permission", "POST", { request_id: req.request_id, decision: "allow_once" });
    });

    const alwaysBtn = document.createElement("button");
    alwaysBtn.type = "button";
    alwaysBtn.className = "perm-btn";
    alwaysBtn.textContent = "Always";
    alwaysBtn.addEventListener("click", () => {
      api("/api/permission", "POST", { request_id: req.request_id, decision: "allow_session" });
    });

    const denyBtn = document.createElement("button");
    denyBtn.type = "button";
    denyBtn.className = "perm-btn danger";
    denyBtn.textContent = "Decline";
    denyBtn.addEventListener("click", () => {
      api("/api/permission", "POST", { request_id: req.request_id, decision: "deny" });
    });

    actions.append(allowBtn, alwaysBtn, denyBtn);
    card.appendChild(actions);
    return card;
  }

  function showPermissionCard(req) {
    activePermissionReq = req;
    ensureLiveTurn();
    liveTurnEl.appendChild(createPermissionNode(req));
    scrollFeedToBottom();
    if (uiMode === "orb") {
      setMode("bubble", { activate: false, context: "Permission" });
    }
    if (uiMode === "bubble") {
      renderBubbleContent();
    }
    resetIdleTimer();
  }

  function resolvePermissionCard(requestId) {
    if (activePermissionReq && activePermissionReq.request_id === requestId) {
      activePermissionReq = null;
    }
    const cards = document.querySelectorAll(`[data-req-id="${requestId}"]`);
    cards.forEach((c) => c.remove());
    if (uiMode === "bubble") {
      renderBubbleContent();
    }
    resetIdleTimer();
  }

  function renderSnapshot(snap) {
    feed.innerHTML = "";
    liveTurnEl = null;
    liveTraceListEl = null;
    liveTraceItems = [];
    latestAssistantMsg = null;
    for (const msg of snap.messages || []) {
      if (msg.role === "user") appendUserMessage(msg);
      else appendAssistantMessage(msg, false);
    }
    if (snap.settings) {
      settingsCache = snap.settings;
      btnBubbleMic.classList.toggle("live", Boolean(settingsCache.live_active));
    }
    applyState(snap.state, snap.label, snap.subline);
    syncHeroCompact();
  }

  // Glitch-free dragging & tap-to-activate / tap-to-speak
  let orbDragState = null;

  orbTrigger.addEventListener("mousedown", (e) => {
    if (e.button !== 0) return;
    orbDragState = { startX: e.clientX, startY: e.clientY, dragged: false };
    resetIdleTimer();
  });

  window.addEventListener("mousemove", (e) => {
    if (!orbDragState || orbDragState.dragged) return;
    if (Math.hypot(e.clientX - orbDragState.startX, e.clientY - orbDragState.startY) > 4) {
      orbDragState.dragged = true;
      postWindowMessage({ action: "startDrag" });
    }
  });

  window.addEventListener("mouseup", () => {
    if (!orbDragState) return;
    const wasDragged = orbDragState.dragged;
    orbDragState = null;
    if (wasDragged) return;

    if (uiMode === "orb" || uiMode === "bubble") {
      setMode("expanded", { activate: true });
    } else {
      api("/api/live/toggle", "POST", {});
    }
  });

  holoShell.addEventListener("mousedown", (e) => {
    if (e.button !== 0) return;
    if (
      e.target.closest(
        "#orb-trigger, #bubble-panel, button, textarea, input, select, a, .prose, .turn-user, .trace-item, .permission-card"
      )
    ) {
      return;
    }
    postWindowMessage({ action: "startDrag" });
  });

  bubblePanel.addEventListener("mousedown", (e) => {
    if (e.button !== 0) return;
    if (e.target.closest("button, input, a, .prose, .trace-item, .permission-card")) {
      return;
    }
    postWindowMessage({ action: "startDrag" });
  });

  btnDock.addEventListener("click", () => setMode("orb", { activate: false }));
  btnClose.addEventListener("click", () => postWindowMessage({ action: "close" }));
  btnBubbleExpand.addEventListener("click", () => setMode("expanded", { activate: true }));
  btnBubbleClose.addEventListener("click", () => setMode("orb", { activate: false }));
  btnBubbleMic.addEventListener("click", () => api("/api/live/toggle", "POST", {}));

  bubbleInput.addEventListener("focus", () => {
    postWindowMessage({ action: "focusForInput" });
    resetIdleTimer();
  });

  bubbleInput.addEventListener("input", resetIdleTimer);

  bubbleForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const text = bubbleInput.value.trim();
    if (!text) return;
    bubbleInput.value = "";
    latestAssistantMsg = null;
    await api("/api/chat", "POST", { text });
    resetIdleTimer();
  });

  // SSE stream
  const es = new EventSource(`/api/events?token=${encodeURIComponent(TOKEN)}`);
  es.addEventListener("snapshot", (ev) => renderSnapshot(JSON.parse(ev.data)));
  es.addEventListener("state", (ev) => {
    const data = JSON.parse(ev.data);
    applyState(data.state, data.label, data.subline);
  });
  es.addEventListener("level", (ev) => {
    const data = JSON.parse(ev.data);
    orb.setLevel(data.value);
  });
  es.addEventListener("settings", (ev) => {
    settingsCache = JSON.parse(ev.data);
    btnBubbleMic.classList.toggle("live", Boolean(settingsCache.live_active));
    resetIdleTimer();
  });
  es.addEventListener("user_message", (ev) => {
    appendUserMessage(JSON.parse(ev.data));
    ensureLiveTurn();
    if (uiMode === "bubble") {
      renderBubbleContent();
    }
    resetIdleTimer();
  });
  es.addEventListener("thinking_delta", (ev) => {
    const data = JSON.parse(ev.data);
    ensureLiveTurn();
    applyState(currentState, "Thinking...", data.preview || "");
  });
  es.addEventListener("trace", (ev) => {
    const item = JSON.parse(ev.data);
    liveTraceItems.push(item);
    ensureLiveTurn();
    liveTraceListEl.appendChild(buildTraceElement(item));
    scrollFeedToBottom();
    if (uiMode === "bubble") {
      renderBubbleContent();
    }
  });
  es.addEventListener("companion_dock", (ev) => {
    const data = JSON.parse(ev.data);
    const target = String(data.target || "App").trim();
    setMode("bubble", { activate: false, context: target });
    renderBubbleContent();
  });
  es.addEventListener("assistant_message", (ev) => {
    appendAssistantMessage(JSON.parse(ev.data), true);
  });
  es.addEventListener("permission_request", (ev) => {
    showPermissionCard(JSON.parse(ev.data));
  });
  es.addEventListener("permission_resolved", (ev) => {
    resolvePermissionCard(JSON.parse(ev.data).request_id);
  });
  es.addEventListener("cleared", () => {
    feed.innerHTML = "";
    liveTurnEl = null;
    liveTraceListEl = null;
    liveTraceItems = [];
    latestAssistantMsg = null;
    syncHeroCompact();
    if (uiMode === "bubble") {
      setMode("orb", { activate: false });
    }
  });

  function autoResizeInput() {
    promptInput.style.height = "auto";
    promptInput.style.height = `${Math.min(110, promptInput.scrollHeight)}px`;
    resetIdleTimer();
  }

  async function submitPrompt() {
    const text = promptInput.value.trim();
    if (!text) {
      if (["thinking", "speaking", "agy", "permission"].includes(currentState)) {
        await api("/api/interrupt", "POST", {});
      } else {
        await api("/api/live/toggle", "POST", {});
      }
      return;
    }
    promptInput.value = "";
    autoResizeInput();
    await api("/api/chat", "POST", { text });
    resetIdleTimer();
  }

  chatForm.addEventListener("submit", (e) => {
    e.preventDefault();
    submitPrompt();
  });

  promptInput.addEventListener("input", autoResizeInput);
  promptInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      submitPrompt();
    }
  });

  window.addEventListener("keydown", (e) => {
    resetIdleTimer();
    if (e.key === "Escape") {
      api("/api/interrupt", "POST", {});
      return;
    }
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
      e.preventDefault();
      api("/api/clear", "POST", {});
      return;
    }
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "m") {
      e.preventDefault();
      api("/api/settings", "POST", { mute: !settingsCache.mute });
      return;
    }
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "t") {
      e.preventDefault();
      api("/api/settings", "POST", { think: !settingsCache.think });
      return;
    }
    if (
      uiMode === "expanded" &&
      !e.metaKey &&
      !e.ctrlKey &&
      !e.altKey &&
      e.key.length === 1 &&
      document.activeElement !== promptInput
    ) {
      promptInput.focus();
    }
  });

  resetIdleTimer();
})();
