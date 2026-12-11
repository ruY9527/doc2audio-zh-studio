/* ==========================================================================
 * 中文语音工坊 · Doc2Audio — 官网交互引擎
 * --------------------------------------------------------------------------
 * 零依赖、零构建。全部数据来自 window.SITE_CONFIG / RELEASES / ROADMAP / VOICES。
 * 模块：0 工具函数  1 主题  2 配置渲染  3 导航  4 Hero 场景  5 对比  6 Bento
 *      7 试听  8 版本中心  9 路线图  10 下载  11 FAQ  12 页脚  13 渐显/回顶
 * ========================================================================== */
(function () {
  "use strict";

  /* ------------------------------ 0. 工具 ------------------------------ */
  var $ = function (sel, root) { return (root || document).querySelector(sel); };
  var $$ = function (sel, root) {
    return Array.prototype.slice.call((root || document).querySelectorAll(sel));
  };

  var CFG = window.SITE_CONFIG || {};
  var RELEASES = Array.isArray(window.RELEASES) ? window.RELEASES.slice() : [];
  var ROADMAP = window.ROADMAP || { columns: [] };
  var VOICES = Array.isArray(window.VOICES) ? window.VOICES.slice() : [];

  /** 把 {repo} / {version} 占位符替换成真实值 */
  function tpl(str, extra) {
    if (typeof str !== "string") return "";
    var out = str
      .replace(/\{repo\}/g, CFG.githubRepo || "")
      .replace(/\{version\}/g, latestVersion());
    if (extra) {
      Object.keys(extra).forEach(function (k) {
        out = out.split("{" + k + "}").join(extra[k]);
      });
    }
    return out;
  }

  function latestVersion() {
    return RELEASES.length ? String(RELEASES[0].version) : "0.0.0";
  }

  function vTag(v) {
    var s = String(v || "").trim();
    return s.charAt(0).toLowerCase() === "v" ? s : "v" + s;
  }

  function esc(str) {
    return String(str == null ? "" : str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  /** 数据里的 [标签] 语法在正文中渲染成彩色药丸；其余内容转义 */
  function richText(str) {
    return esc(str).replace(/\[[^\[\]]{1,24}\]/g, function (m) {
      var kind = "blue";
      if (/声音|女声|男声|默认声音/.test(m)) kind = "violet";
      else if (/强调|语气|语速|轻声/.test(m)) kind = "amber";
      return '<span class="tag tag--' + kind + '">' + m + "</span>";
    });
  }

  var TYPE_META = {
    major: { label: "重大发布", emoji: "🚀", key: "重要" },
    feature: { label: "功能新增", emoji: "✨", key: "新增" },
    improve: { label: "优化改进", emoji: "⚡", key: "优化" },
    fix: { label: "问题修复", emoji: "🐛", key: "修复" }
  };

  function typeMeta(t) {
    return TYPE_META[t] || { label: "其他", emoji: "•", key: "" };
  }

  /* ------------------------------ 1. 主题 ------------------------------ */
  var THEME_KEY = "d2a-theme";
  var root = document.documentElement;

  function readTheme() {
    try {
      var saved = localStorage.getItem(THEME_KEY);
      if (saved === "light" || saved === "dark") return saved;
    } catch (e) { /* 隐私模式下 localStorage 会抛错，忽略即可 */ }
    try {
      if (window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches) {
        return "dark";
      }
    } catch (e) { /* noop */ }
    return "light";
  }

  function applyTheme(mode, persist) {
    root.setAttribute("data-theme", mode);
    var meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute("content", mode === "dark" ? "#0b1120" : "#4F46E5");
    if (persist) {
      try { localStorage.setItem(THEME_KEY, mode); } catch (e) { /* noop */ }
    }
    var btn = $("#themeToggle");
    if (btn) {
      btn.setAttribute("aria-label", mode === "dark" ? "切换到浅色模式" : "切换到深色模式");
      btn.title = btn.getAttribute("aria-label");
    }
  }

  function initTheme() {
    applyTheme(readTheme(), false);
    var btn = $("#themeToggle");
    if (!btn) return;
    btn.addEventListener("click", function () {
      var next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
      applyTheme(next, true);
    });
    // 用户没手动选过时，跟随系统变化
    if (window.matchMedia) {
      var mq = window.matchMedia("(prefers-color-scheme: dark)");
      var onChange = function (e) {
        var saved = null;
        try { saved = localStorage.getItem(THEME_KEY); } catch (err) { /* noop */ }
        if (!saved) applyTheme(e.matches ? "dark" : "light", false);
      };
      if (mq.addEventListener) mq.addEventListener("change", onChange);
      else if (mq.addListener) mq.addListener(onChange);
    }
  }

  /* ------------------------------ 2. 配置渲染 ------------------------------ */
  function fillConfigText() {
    $$("[data-cfg]").forEach(function (el) {
      var path = el.getAttribute("data-cfg").split(".");
      var val = CFG;
      for (var i = 0; i < path.length; i++) {
        if (val == null) break;
        val = val[path[i]];
      }
      if (typeof val === "string") el.textContent = tpl(val);
    });

    var repoUrl = "https://github.com/" + (CFG.githubRepo || "");
    var navGh = $("#navGithub");
    if (navGh) navGh.href = repoUrl;
    var heroRepo = $("#heroRepo");
    if (heroRepo) heroRepo.href = repoUrl;

    // 信任条
    var trust = $("#trustbar");
    if (trust && CFG.hero && CFG.hero.trust) {
      trust.innerHTML = CFG.hero.trust
        .map(function (t) { return "<li>" + esc(t) + "</li>"; })
        .join("");
    }

    // 动态版本号（徽章 / 首屏公告 / 下载按钮 / 页脚）
    var v = vTag(latestVersion());
    var badge = $("#navVersion");
    if (badge) {
      badge.textContent = v;
      badge.addEventListener("click", function (e) {
        // 徽章在 <a class="nav__brand"> 内部，必须拦住外层锚点跳转
        e.preventDefault();
        e.stopPropagation();
        goAnchor("#versions");
      });
    }
    var heroVer = $("#heroVer");
    if (heroVer) heroVer.textContent = v;
    var dlVer = $("#downloadVer");
    if (dlVer) dlVer.textContent = v;
    var ftVer = $("#footerVersion");
    if (ftVer) ftVer.textContent = v;

    var announce = $("#announceText");
    if (announce && CFG.hero) {
      var txt = tpl(CFG.hero.announcement || "");
      announce.textContent = txt.indexOf("v") === 0 ? txt : v + " " + txt;
    }

    var year = $("#year");
    if (year) year.textContent = String(new Date().getFullYear());
  }

  /* ------------------------------ 3. 导航 ------------------------------ */
  function navTargetHref(item) {
    return item.hash || "#" + item.id;
  }

  function bindNavClick(link, item) {
    link.addEventListener("click", function (e) {
      e.preventDefault();
      if (item.tab) switchPanel(item.tab);
      goAnchor("#" + item.id);
      closeDrawer();
    });
  }

  function renderNav() {
    var items = Array.isArray(CFG.nav) ? CFG.nav : [];
    var desktop = $("#navLinks");
    var drawer = $("#drawerLinks");

    if (desktop) {
      desktop.innerHTML = "";
      items.forEach(function (item) {
        var a = document.createElement("a");
        a.className = "nav__link";
        a.href = navTargetHref(item);
        a.textContent = item.label;
        if (item.id) a.setAttribute("data-spy", item.id);
        bindNavClick(a, item);
        desktop.appendChild(a);
      });
    }

    if (drawer) {
      drawer.innerHTML = "";
      items.forEach(function (item) {
        var a = document.createElement("a");
        a.className = "drawer__link";
        a.href = navTargetHref(item);
        a.textContent = item.label;
        bindNavClick(a, item);
        drawer.appendChild(a);
      });
    }
  }

  function goAnchor(hash) {
    var el = document.querySelector(hash);
    if (!el) return;
    var top = el.getBoundingClientRect().top + window.pageYOffset - 78;
    var reduce = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    window.scrollTo({ top: top, behavior: reduce ? "auto" : "smooth" });
    if (history.replaceState) history.replaceState(null, "", hash);
  }

  function initScrollState() {
    var nav = $("#nav");
    var toTop = $("#toTop");
    var onScroll = function () {
      var y = window.pageYOffset || document.documentElement.scrollTop;
      if (nav) nav.classList.toggle("is-scrolled", y > 8);
      if (toTop) toTop.classList.toggle("is-on", y > 640);
      spy(y);
    };
    window.addEventListener("scroll", onScroll, { passive: true });
    onScroll();

    if (toTop) {
      toTop.addEventListener("click", function () {
        window.scrollTo({ top: 0, behavior: "smooth" });
      });
    }
  }

  var spySections = [];
  function initSpySections() {
    spySections = ["why", "features", "voices", "versions", "download", "faq"]
      .map(function (id) { return document.getElementById(id); })
      .filter(Boolean);
  }
  var lastSpy = "";
  function spy(y) {
    if (!spySections.length) return;
    var current = "";
    for (var i = 0; i < spySections.length; i++) {
      var el = spySections[i];
      if (el.offsetTop - 120 <= y) current = el.id;
    }
    if (current === lastSpy) return;
    lastSpy = current;
    $$(".nav__link").forEach(function (a) {
      a.classList.toggle("is-active", a.getAttribute("data-spy") === current);
    });
  }

  function initDrawer() {
    var drawer = $("#mobileDrawer");
    var burger = $("#navBurger");
    if (!drawer || !burger) return;

    var open = function () {
      drawer.classList.add("is-open");
      drawer.setAttribute("aria-hidden", "false");
      burger.setAttribute("aria-expanded", "true");
      document.body.style.overflow = "hidden";
    };
    var close = function () {
      drawer.classList.remove("is-open");
      drawer.setAttribute("aria-hidden", "true");
      burger.setAttribute("aria-expanded", "false");
      document.body.style.overflow = "";
    };

    burger.addEventListener("click", open);
    $$("[data-drawer-close]").forEach(function (el) {
      el.addEventListener("click", close);
    });
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape") close();
    });
    window.closeDrawer = close;
    window.openDrawer = open;
  }
  function closeDrawer() {
    if (typeof window.closeDrawer === "function") window.closeDrawer();
  }

  /* ------------------------------ 4. Hero 场景 ------------------------------ */
  function initScenes() {
    var tabs = $$(".mock__tab");
    if (!tabs.length) return;

    var activate = function (name) {
      tabs.forEach(function (t) {
        var on = t.getAttribute("data-scene") === name;
        t.classList.toggle("is-active", on);
        t.setAttribute("aria-selected", on ? "true" : "false");
      });
      $$(".mock__body.scene").forEach(function (p) {
        var on = p.id === "scene-" + name;
        p.classList.toggle("is-active", on);
        if (on) {
          p.hidden = false;
          // 重新触发入场动画
          p.style.animation = "none";
          void p.offsetWidth;
          p.style.animation = "";
        } else {
          p.hidden = true;
        }
      });
    };

    tabs.forEach(function (tab) {
      tab.addEventListener("click", function () {
        activate(tab.getAttribute("data-scene"));
      });
      tab.addEventListener("keydown", function (e) {
        var i = tabs.indexOf(tab);
        var next = null;
        if (e.key === "ArrowRight") next = tabs[(i + 1) % tabs.length];
        if (e.key === "ArrowLeft") next = tabs[(i - 1 + tabs.length) % tabs.length];
        if (next) {
          e.preventDefault();
          next.focus();
          activate(next.getAttribute("data-scene"));
        }
      });
    });
  }

  /* ------------------------------ 5. 对比区 ------------------------------ */
  function renderCompare() {
    var c = CFG.comparison;
    if (!c) return;
    var pairs = [
      ["#cmpBeforeTitle", c.before.title],
      ["#cmpBeforeSub", c.before.subtitle],
      ["#cmpAfterTitle", c.after.title],
      ["#cmpAfterSub", c.after.subtitle]
    ];
    pairs.forEach(function (p) {
      var el = $(p[0]);
      if (el && p[1]) el.textContent = p[1];
    });

    var before = $("#cmpBeforeList");
    if (before && c.before.items) {
      before.innerHTML = c.before.items.map(function (t) {
        return "<li>" + esc(t) + "</li>";
      }).join("");
    }
    var after = $("#cmpAfterList");
    if (after && c.after.items) {
      after.innerHTML = c.after.items.map(function (t) {
        return "<li>" + esc(t) + "</li>";
      }).join("");
    }
  }

  /* ------------------------------ 6. Bento ------------------------------ */
  var ICONS = {
    pulse:
      '<path d="M2.6 12h4.2l2.4-6.4 3.6 12.8L15.8 12h5.6"/>',
    users:
      '<circle cx="9" cy="8.4" r="3.2"/><path d="M2.8 19.4c.5-3.1 3.1-5.2 6.2-5.2s5.7 2.1 6.2 5.2"/><path d="M16.4 6.2a3 3 0 0 1 0 5.6M18 14.6c2 .6 3.4 2.3 3.8 4.8"/>',
    caption:
      '<rect x="2.6" y="5" width="18.8" height="14" rx="3"/><path d="M6.6 11.4h4.2M13.2 11.4h4.2M6.6 15.2h7.6"/>',
    file:
      '<path d="M13.4 3.2H7a2 2 0 0 0-2 2v13.6a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8.8Z"/><path d="M13.4 3.2v5.6h5.6M8.6 13h6.8M8.6 16.6h4.6"/>',
    layers:
      '<path d="M12 3.2 3 7.8l9 4.6 9-4.6Z"/><path d="m3 12.4 9 4.6 9-4.6M3 16.8l9 4.6 9-4.6"/>',
    window:
      '<rect x="2.8" y="4.4" width="18.4" height="15.2" rx="2.6"/><path d="M2.8 9.2h18.4M7.4 6.8h.01M10.2 6.8h.01M13 6.8h.01"/>'
  };

  function svgIcon(name) {
    var body = ICONS[name] || ICONS.pulse;
    return (
      '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" ' +
      'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + body + "</svg>"
    );
  }

  function renderBento() {
    var host = $("#bento");
    if (!host || !Array.isArray(CFG.features)) return;

    host.innerHTML = CFG.features.map(function (f) {
      var pills = (f.pills || [])
        .map(function (p) { return "<code>" + esc(p) + "</code>"; })
        .join("");
      var stat = (f.stat || [])
        .map(function (s) {
          return "<div><b>" + esc(s.v) + "</b><span>" + esc(s.k) + "</span></div>";
        })
        .join("");
      return (
        '<article class="bento__card reveal' +
        (f.size === "wide" ? " bento__card--wide" : "") +
        '">' +
        '<div class="bento__ico">' + svgIcon(f.icon) + "</div>" +
        '<h3 class="bento__title">' + esc(f.title) + "</h3>" +
        '<p class="bento__desc">' + esc(f.desc) + "</p>" +
        (pills ? '<div class="bento__pills">' + pills + "</div>" : "") +
        (stat ? '<div class="bento__stat">' + stat + "</div>" : "") +
        "</article>"
      );
    }).join("");

    // 指针跟随光斑
    $$(".bento__card").forEach(function (card) {
      card.addEventListener("pointermove", function (e) {
        var r = card.getBoundingClientRect();
        card.style.setProperty("--mx", ((e.clientX - r.left) / r.width) * 100 + "%");
        card.style.setProperty("--my", ((e.clientY - r.top) / r.height) * 100 + "%");
      });
    });

    observeReveals(host);
  }

  /* ------------------------------ 7. 试听 ------------------------------ */
  var audio = null;            // 唯一在播的 <audio>
  var activeVoiceId = null;    // 当前播放的 voice id
  var voiceNodes = {};         // id -> { card, btn, bar, dur }

  function fmtTime(sec) {
    if (!isFinite(sec) || sec < 0) sec = 0;
    var m = Math.floor(sec / 60);
    var s = Math.floor(sec % 60);
    return m + ":" + (s < 10 ? "0" + s : s);
  }

  function stopAudio() {
    if (audio) {
      try { audio.pause(); } catch (e) { /* noop */ }
      audio = null;
    }
    if (activeVoiceId) {
      var prev = voiceNodes[activeVoiceId];
      if (prev) {
        prev.card.classList.remove("is-playing");
        prev.btn.setAttribute("aria-label", "试听 " + prev.name);
        prev.bar.style.width = "0%";
        if (prev.dur) prev.dur.textContent = prev.duration || "--:--";
        var ico = prev.btn.querySelector("svg");
        if (ico) ico.outerHTML = PLAY_SVG;
      }
    }
    activeVoiceId = null;
  }

  var PLAY_SVG =
    '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">' +
    '<path d="M8.5 5.6a1 1 0 0 1 1.5-.87l8 6.4a1 1 0 0 1 0 1.74l-8 6.4a1 1 0 0 1-1.5-.87Z"/></svg>';
  var PAUSE_SVG =
    '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">' +
    '<rect x="7" y="5" width="3.6" height="14" rx="1.2"/><rect x="13.4" y="5" width="3.6" height="14" rx="1.2"/></svg>';

  function buildWave(bars) {
    var out = "";
    for (var i = 0; i < bars; i++) {
      // 用确定性伪随机，保证每次刷新形态一致
      var h = 26 + ((Math.sin(i * 1.7) + 1) / 2) * 70;
      var d = ((Math.sin(i * 2.3) + 1) / 2) * 1.3;
      out += '<i style="--h:' + h.toFixed(0) + "%;--d:" + d.toFixed(2) + '"></i>';
    }
    return out;
  }

  function renderVoices() {
    var host = $("#voiceGrid");
    if (!host) return;
    if (!VOICES.length) {
      host.innerHTML = '<p class="empty">暂无播音员数据。</p>';
      return;
    }

    host.innerHTML = VOICES.map(function (v) {
      var cls = "voice voice--" + (v.gender === "male" ? "male" : "female");
      return (
        '<article class="' + cls + '" data-voice="' + esc(v.id) + '" data-gender="' + esc(v.gender) + '">' +
        '<div class="voice__top">' +
        '<span class="voice__avatar" aria-hidden="true">' + esc(String(v.name).charAt(0)) + "</span>" +
        '<div class="voice__id">' +
        '<div class="voice__name">' + esc(v.name) +
        '<span class="voice__label">' + esc(v.genderLabel || "") + "</span>" +
        (v.badge ? '<span class="voice__badge">' + esc(v.badge) + "</span>" : "") +
        "</div>" +
        '<div class="voice__style">' + esc(v.style) + "</div>" +
        "</div></div>" +
        '<div class="voice__scene"><span>' + esc(v.scene) + "</span></div>" +
        '<div class="voice__ctrl">' +
        '<button class="voice__play" type="button" aria-label="试听 ' + esc(v.name) + '">' +
        PLAY_SVG + "<span>试听</span></button>" +
        '<div class="voice__wave" aria-hidden="true">' + buildWave(24) + "</div>" +
        '<span class="voice__dur">--:--</span>' +
        "</div>" +
        '<div class="voice__bar" aria-hidden="true"><i></i></div>' +
        "</article>"
      );
    }).join("");

    VOICES.forEach(function (v) {
      var card = host.querySelector('[data-voice="' + v.id + '"]');
      if (!card) return;
      var btn = card.querySelector(".voice__play");
      var bar = card.querySelector(".voice__bar i");
      var dur = card.querySelector(".voice__dur");
      var node = { card: card, btn: btn, bar: bar, dur: dur, name: v.name, duration: "--:--" };
      voiceNodes[v.id] = node;

      btn.addEventListener("click", function () { toggleVoice(v, node); });

      // 预取时长（只读 metadata，不会自动播放）
      try {
        var probe = new Audio();
        probe.preload = "metadata";
        probe.src = v.audio;
        probe.addEventListener("loadedmetadata", function () {
          node.duration = fmtTime(probe.duration);
          if (activeVoiceId !== v.id) node.dur.textContent = node.duration;
        });
      } catch (e) { /* noop */ }
    });

    // 性别筛选
    $$(".seg__btn").forEach(function (b) {
      b.addEventListener("click", function () {
        var g = b.getAttribute("data-gender");
        $$(".seg__btn").forEach(function (x) {
          var on = x === b;
          x.classList.toggle("is-active", on);
          x.setAttribute("aria-selected", on ? "true" : "false");
        });
        $$(".voice").forEach(function (card) {
          card.hidden = !(g === "all" || card.getAttribute("data-gender") === g);
        });
        // 隐藏了正在播放的那位就停下
        var activeCard = activeVoiceId ? voiceNodes[activeVoiceId].card : null;
        if (activeCard && activeCard.hidden) stopAudio();
      });
    });

    // 计数
    var counts = { all: VOICES.length, female: 0, male: 0 };
    VOICES.forEach(function (v) { counts[v.gender === "male" ? "male" : "female"]++; });
    $$("[data-count]").forEach(function (el) {
      var k = el.getAttribute("data-count");
      if (typeof counts[k] === "number") el.textContent = String(counts[k]);
    });
  }

  function toggleVoice(v, node) {
    // 正在播这条 → 暂停
    if (activeVoiceId === v.id && audio && !audio.paused) {
      audio.pause();
      node.card.classList.remove("is-playing");
      node.btn.querySelector("svg").outerHTML = PLAY_SVG;
      node.btn.setAttribute("aria-label", "试听 " + v.name);
      return;
    }
    stopAudio();

    audio = new Audio(v.audio);
    audio.preload = "auto";
    activeVoiceId = v.id;
    node.card.classList.add("is-playing");
    node.btn.querySelector("svg").outerHTML = PAUSE_SVG;
    node.btn.setAttribute("aria-label", "暂停 " + v.name);

    var myAudio = audio;
    myAudio.addEventListener("timeupdate", function () {
      if (audio !== myAudio) return;
      var pct = myAudio.duration ? (myAudio.currentTime / myAudio.duration) * 100 : 0;
      node.bar.style.width = pct + "%";
      node.dur.textContent = fmtTime(myAudio.currentTime) + " / " + (node.duration || "--:--");
    });
    myAudio.addEventListener("ended", function () {
      node.bar.style.width = "0%";
      node.dur.textContent = node.duration || "--:--";
      node.card.classList.remove("is-playing");
      node.btn.querySelector("svg").outerHTML = PLAY_SVG;
      activeVoiceId = null;
      audio = null;
    });
    myAudio.addEventListener("error", function () {
      toast("音频加载失败，检查 docs/assets/audio/ 是否存在");
      stopAudio();
    });

    var p = myAudio.play();
    if (p && typeof p.catch === "function") {
      p.catch(function () {
        toast("浏览器阻止了播放，再点一次试试");
        stopAudio();
      });
    }
  }

  /* ------------------------------ 8. 版本中心 ------------------------------ */
  var relState = { type: "all", q: "" };

  function switchPanel(name) {
    $$(".panel-tab").forEach(function (t) {
      var on = t.getAttribute("data-panel") === name;
      t.classList.toggle("is-active", on);
      t.setAttribute("aria-selected", on ? "true" : "false");
    });
    $$(".panel").forEach(function (p) {
      var on = p.id === "panel-" + name;
      p.classList.toggle("is-active", on);
      p.hidden = !on;
    });
  }

  function initPanelTabs() {
    $$(".panel-tab").forEach(function (t) {
      t.addEventListener("click", function () { switchPanel(t.getAttribute("data-panel")); });
    });
    // 支持直接以 #roadmap 进入
    if (location.hash === "#roadmap") switchPanel("roadmap");
    window.addEventListener("hashchange", function () {
      if (location.hash === "#roadmap") switchPanel("roadmap");
      if (location.hash === "#versions") switchPanel("changelog");
    });
  }

  function renderReleaseFilters() {
    var host = $("#releaseFilters");
    if (!host) return;

    // 计数口径：优先数条目；某类型只出现在整版级别（如 major）时退化为数版本，
    // 避免出现「重大发布 0」这种看着像没内容、其实能筛出两个版本的徽章。
    var itemCounts = {};
    var verCounts = {};
    RELEASES.forEach(function (r) {
      verCounts[r.type] = (verCounts[r.type] || 0) + 1;
      (r.items || []).forEach(function (it) {
        itemCounts[it.type] = (itemCounts[it.type] || 0) + 1;
      });
    });
    var counts = { all: 0 };
    Object.keys(TYPE_META).forEach(function (k) {
      counts[k] = itemCounts[k] || verCounts[k] || 0;
    });

    var defs = [{ id: "all", label: "全部", emoji: "" }].concat(
      Object.keys(TYPE_META).map(function (k) {
        return { id: k, label: TYPE_META[k].label, emoji: TYPE_META[k].emoji };
      })
    );

    host.innerHTML = defs.map(function (d) {
      var n = d.id === "all" ? RELEASES.length : counts[d.id] || 0;
      return (
        '<button class="chips__btn' + (d.id === "all" ? " is-active" : "") +
        '" type="button" data-type="' + d.id + '" aria-pressed="' + (d.id === "all") + '">' +
        (d.emoji ? d.emoji + " " : "") + esc(d.label) +
        (d.id === "all" ? "" : ' <span class="chips__n">' + n + "</span>") +
        "</button>"
      );
    }).join("");

    $$(".chips__btn", host).forEach(function (b) {
      b.addEventListener("click", function () {
        relState.type = b.getAttribute("data-type");
        $$(".chips__btn", host).forEach(function (x) {
          var on = x === b;
          x.classList.toggle("is-active", on);
          x.setAttribute("aria-pressed", on ? "true" : "false");
        });
        renderTimeline();
      });
    });

    var input = $("#releaseSearch");
    var clear = $("#releaseSearchClear");
    if (input) {
      var timer = null;
      input.addEventListener("input", function () {
        clearTimeout(timer);
        var val = input.value.trim();
        timer = setTimeout(function () {
          relState.q = val.toLowerCase();
          if (clear) clear.hidden = !val;
          renderTimeline();
        }, 130);
      });
    }
    if (clear && input) {
      clear.addEventListener("click", function () {
        input.value = "";
        relState.q = "";
        clear.hidden = true;
        renderTimeline();
        input.focus();
      });
    }
  }

  function releaseMatches(r) {
    if (relState.type !== "all") {
      var hit = (r.type === relState.type) ||
        (r.items || []).some(function (it) { return it.type === relState.type; });
      if (!hit) return false;
    }
    if (!relState.q) return true;
    var hay = [
      "v" + r.version,
      r.version,
      r.date,
      r.title,
      r.summary
    ].concat((r.items || []).map(function (it) { return it.text; }))
      .concat(r.notes || [])
      .join(" ")
      .toLowerCase();
    return hay.indexOf(relState.q) !== -1;
  }

  function renderTimeline() {
    var host = $("#timeline");
    var empty = $("#timelineEmpty");
    var countEl = $("#changelogCount");
    if (!host) return;

    if (countEl) countEl.textContent = String(RELEASES.length);

    var list = RELEASES.filter(releaseMatches);

    if (!list.length) {
      host.innerHTML = "";
      if (empty) empty.hidden = false;
      return;
    }
    if (empty) empty.hidden = true;

    var latest = latestVersion();

    host.innerHTML = list.map(function (r) {
      var isLatest = String(r.version) === String(latest);
      var meta = typeMeta(r.type);
      var items = (r.items || []).filter(function (it) {
        // 已用类型筛选时，只展示该类型的条目，避免噪音
        return relState.type === "all" || it.type === relState.type;
      });
      // 关键词搜索时再按关键词收窄条目，但至少保留整版信息
      if (relState.q) {
        var narrowed = items.filter(function (it) {
          return it.text.toLowerCase().indexOf(relState.q) !== -1;
        });
        if (narrowed.length) items = narrowed;
      }

      var itemHtml = items.map(function (it) {
        var m = typeMeta(it.type);
        return (
          '<li class="rel__item rel__item--' + esc(it.type || "feature") + '">' +
          '<span class="rel__item-dot" aria-hidden="true"></span>' +
          (m.key ? '<span class="rel__item-k">' + esc(m.key) + "</span>" : "") +
          "<span>" + richText(it.text) + "</span></li>"
        );
      }).join("");

      var notes = (r.notes || []).map(function (n) {
        return "<div>" + richText(n) + "</div>";
      }).join("");

      var dlUrl =
        "https://github.com/" + (CFG.githubRepo || "") + "/releases/tag/v" + r.version;

      return (
        '<article class="rel' + (isLatest ? " rel--latest" : "") + '">' +
        '<div class="rel__head">' +
        '<span class="rel__ver">v' + esc(r.version) + "</span>" +
        '<span class="rel__date">' + esc(r.date) + "</span>" +
        '<span class="rel__type type--' + esc(r.type || "feature") + '">' +
        (meta.emoji ? meta.emoji + " " : "") + esc(meta.label) + "</span>" +
        (isLatest && r.tag ? '<span class="rel__tag">' + esc(r.tag) + "</span>" : "") +
        "</div>" +
        '<h3 class="rel__title">' + esc(r.title || "") + "</h3>" +
        '<p class="rel__summary">' + esc(r.summary || "") + "</p>" +
        (itemHtml ? '<ul class="rel__items">' + itemHtml + "</ul>" : "") +
        (notes ? '<div class="rel__notes">' + notes + "</div>" : "") +
        '<div class="rel__foot">' +
        '<a class="rel__dl" href="' + esc(dlUrl) + '" target="_blank" rel="noopener">下载此版本' +
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" ' +
        'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12h13m0 0-5-5m5 5-5 5"/></svg></a>' +
        '<span class="rel__count">' + (r.items || []).length + " 项变更</span>" +
        "</div></article>"
      );
    }).join("");
  }

  /* ------------------------------ 9. 路线图 ------------------------------ */
  function renderRoadmap() {
    var host = $("#roadmapBoard");
    if (!host || !ROADMAP || !Array.isArray(ROADMAP.columns)) return;

    host.innerHTML = ROADMAP.columns.map(function (c) {
      var items = (c.items || []).map(function (it) {
        var prog = typeof it.progress === "number"
          ? '<div class="card__prog"><div class="card__prog-track"><i style="width:' +
            Math.max(0, Math.min(100, it.progress)) + '%"></i></div>' +
            '<span class="card__prog-n">' + it.progress + "%</span></div>"
          : "";
        return (
          '<article class="card">' +
          '<div class="card__top">' +
          '<span class="card__dot" aria-hidden="true"></span>' +
          '<span class="card__title">' + esc(it.title) + "</span>" +
          (it.version ? '<span class="card__ver">' + esc(it.version) + "</span>" : "") +
          "</div>" +
          (it.desc ? '<p class="card__desc">' + esc(it.desc) + "</p>" : "") +
          prog +
          "</article>"
        );
      }).join("");

      return (
        '<section class="col col--' + esc(c.status || c.id) + '">' +
        '<header class="col__head">' +
        '<span class="col__emoji" aria-hidden="true">' + esc(c.emoji || "") + "</span>" +
        '<h3 class="col__title">' + esc(c.title) + "</h3>" +
        '<span class="col__n">' + (c.items || []).length + "</span>" +
        "</header>" +
        (c.hint ? '<p class="col__hint">' + esc(c.hint) + "</p>" : "") +
        '<div class="col__items">' + items + "</div>" +
        "</section>"
      );
    }).join("");
  }

  /* ------------------------------ 10. 下载 ------------------------------ */
  var DL_ICONS = {
    portable:
      '<path d="M12 3.2v10.6m0 0 3.8-3.8M12 13.8 8.2 10M4.4 16.6v2.2a1 1 0 0 0 1 1h13.2a1 1 0 0 0 1-1v-2.2"/>',
    installer:
      '<rect x="3" y="4" width="18" height="16" rx="2.4"/><path d="M3 9h18M7.4 6.6h.01M10.2 6.6h.01"/>',
    macos:
      '<path d="M16.2 12.6c0-2 1.6-3 1.7-3.1-.9-1.4-2.4-1.6-2.9-1.6-1.2-.1-2.3.7-2.9.7-.6 0-1.5-.7-2.5-.7-1.3 0-2.5.8-3.2 2-1.4 2.4-.4 5.9 1 7.8.7.9 1.4 1.9 2.4 1.9s1.3-.6 2.5-.6 1.5.6 2.5.6 1.7-.9 2.3-1.8c.7-1 1-2 1-2-.1 0-2.4-1-2.4-3.2Z"/><path d="M14.3 6.6c.5-.6.9-1.5.8-2.4-.8 0-1.8.5-2.4 1.2-.5.5-.9 1.4-.8 2.3.9.1 1.8-.5 2.4-1.1Z"/>',
    linux:
      '<path d="M9.4 9.2c0-2.2.9-3.6 2.6-3.6s2.6 1.4 2.6 3.6v2.1c0 1.5.7 2.3 1.6 3.4.9 1 1.4 1.9 1.4 2.7 0 1.4-1.3 2.4-3.1 2.4h-5c-1.8 0-3.1-1-3.1-2.4 0-.8.5-1.7 1.4-2.7.9-1.1 1.6-1.9 1.6-3.4Z"/><path d="M10.3 9.1h.01M13.7 9.1h.01M11 12.4h2"/>',
    docker:
      '<rect x="3.4" y="10.4" width="3" height="3" rx=".4"/><rect x="7.4" y="10.4" width="3" height="3" rx=".4"/><rect x="11.4" y="10.4" width="3" height="3" rx=".4"/><rect x="7.4" y="6.6" width="3" height="3" rx=".4"/><rect x="11.4" y="6.6" width="3" height="3" rx=".4"/><path d="M3.4 13.4h13.2c1.4 0 2.6-.7 3.2-1.9-1 .1-2 .5-2.6 1.2"/><path d="M4.6 16c1.6 2.6 4.2 3.4 6.6 3.4 3.6 0 6.6-1.8 8.2-5.2"/>',
    source:
      '<path d="m8.6 8.4-4.4 3.6 4.4 3.6M15.4 8.4l4.4 3.6-4.4 3.6M13.4 5.2l-2.8 13.6"/>'
  };

  var DL_FALLBACK_PLATFORMS = [
    { id: "windows", os: "windows", label: "Windows", emoji: "🪟", primary: "portable" },
    { id: "macos", os: "macos", label: "macOS", emoji: "🍎", primary: "macos" },
    { id: "linux", os: "linux", label: "Linux", emoji: "🐧", primary: "linux" },
    { id: "docker", os: "server", label: "Docker / 内网", emoji: "🐳", primary: "docker" },
    { id: "source", os: "any", label: "源码", emoji: "🧑‍💻", primary: "source" }
  ];

  var dlState = { os: "", tab: "" };

  function dlConfig() {
    return CFG.downloads || {};
  }

  function dlPlatforms() {
    var d = dlConfig();
    return Array.isArray(d.platforms) && d.platforms.length ? d.platforms : DL_FALLBACK_PLATFORMS;
  }

  function dlOrder() {
    var d = dlConfig();
    return Array.isArray(d.order) && d.order.length
      ? d.order
      : ["portable", "installer", "macos", "linux", "docker", "source"];
  }

  /** 访客系统识别：优先 userAgentData，其次 platform / userAgent */
  function detectVisitorOS() {
    var data = navigator.userAgentData;
    var platform = String((data && data.platform) || navigator.platform || "").toLowerCase();
    var ua = String(navigator.userAgent || "").toLowerCase();

    if (/mac|iphone|ipad|ipod/.test(platform) || /mac os x|iphone|ipad/.test(ua)) return "macos";
    if (/win/.test(platform) || /windows/.test(ua)) return "windows";
    if (/linux|x11|ubuntu|fedora/.test(platform) || /linux/.test(ua)) return "linux";
    return "windows";
  }

  function currentOS() {
    return dlState.os || detectVisitorOS();
  }

  function dlPlatform(id) {
    var list = dlPlatforms();
    for (var i = 0; i < list.length; i++) {
      if (list[i].id === id) return list[i];
    }
    return null;
  }

  function platformIdForOS(os) {
    var list = dlPlatforms();
    for (var i = 0; i < list.length; i++) {
      if (list[i].os === os) return list[i].id;
    }
    return "windows";
  }

  function activePlatformId() {
    return dlState.tab || platformIdForOS(currentOS());
  }

  /** 首屏该主推哪张卡：用户手动选过就跟着走，否则按访客系统 */
  function heroKey() {
    if (dlState.tab && dlState.tab !== "all") {
      var picked = dlPlatform(dlState.tab);
      if (picked) return picked.primary || picked.id;
    }
    return primaryKeyFor(currentOS());
  }

  /** 当前系统对应的主推卡片 key（windows → portable 等） */
  function primaryKeyFor(os) {
    var list = dlPlatforms();
    for (var i = 0; i < list.length; i++) {
      if (list[i].os === os) return list[i].primary || list[i].id;
    }
    return "portable";
  }

  function platformLabelFor(os) {
    var list = dlPlatforms();
    for (var i = 0; i < list.length; i++) {
      if (list[i].os === os) return list[i].label;
    }
    return "Windows";
  }

  function dlHref(key) {
    var d = dlConfig();
    var c = d[key];
    if (!c) return tpl(d.fallbackUrl || "");
    return c.urlTemplate ? tpl(c.urlTemplate) : tpl(d.fallbackUrl || "");
  }

  /** 首屏主按钮 &「其他系统」快捷入口 */
  function renderHeroDownload() {
    var btn = $("#heroDownload");
    if (!btn) return;
    var d = dlConfig();
    var key = heroKey();
    var card = d[key] || d.portable || {};
    var label = $("#heroDownloadLabel");
    var cta = card.cta || ("下载 " + (card.platform || "最新") + " 版");

    if (label) label.textContent = cta;

    if (key === "docker" || key === "source") {
      btn.setAttribute("href", "#download");
      btn.removeAttribute("target");
      btn.removeAttribute("rel");
    } else {
      btn.setAttribute("href", dlHref(key));
      btn.setAttribute("target", "_blank");
      btn.setAttribute("rel", "noopener");
    }

    var host = $("#heroDlSwitch");
    if (!host) return;
    var others = dlPlatforms().filter(function (p) {
      return (p.primary || p.id) !== key;
    });
    var hint = dlState.tab && dlState.tab !== "all"
      ? "已切换到 " + (dlPlatform(dlState.tab) || {}).label
      : esc(platformLabelFor(currentOS())) + " 已为你选好";
    host.innerHTML =
      '<span class="hero__dl-hint">' + hint + " · 其他系统：</span>" +
      others
        .map(function (p) {
          return (
            '<button class="hero__dl-btn" type="button" data-dl-os="' + esc(p.id) + '">' +
            esc(p.emoji || "") + " " + esc(p.label) +
            "</button>"
          );
        })
        .join("");

    $$("[data-dl-os]", host).forEach(function (b) {
      b.addEventListener("click", function () {
        selectDownloadOS(b.getAttribute("data-dl-os"));
        goAnchor("#download");
      });
    });
  }

  function selectDownloadOS(id) {
    var p = dlPlatform(id);
    dlState.tab = id;
    if (p && p.os && p.os !== "any") dlState.os = p.os;
    renderDownloads();
    renderHeroDownload();
  }

  function downloadCardHtml(key, os) {
    var d = dlConfig();
    var c = d[key];
    if (!c) return "";

    var isPrimary = key === primaryKeyFor(os);
    var meta = (c.meta || []).map(function (m) { return "<span>" + esc(m) + "</span>"; }).join("");
    var action;

    if (c.command) {
      var cmd = tpl(c.command);
      var repoUrl = "https://github.com/" + (CFG.githubRepo || "");
      action =
        '<div class="dl__cmd"><code>' + esc(cmd) + "</code>" +
        '<button class="dl__copy" type="button" data-copy-cmd aria-label="复制命令" title="复制命令">' +
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" ' +
        'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
        '<rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5.5 15H5a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1h9a1 1 0 0 1 1 1v.5"/></svg></button></div>' +
        '<a class="btn btn--outline btn--block dl__cta" href="' + esc(repoUrl) +
        '" target="_blank" rel="noopener">打开仓库</a>';
    } else {
      action =
        '<a class="btn ' + (isPrimary ? "btn--primary" : "btn--outline") + ' btn--block dl__cta" href="' +
        esc(dlHref(key)) + '" target="_blank" rel="noopener" data-dl="' + esc(key) + '">' +
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" ' +
        'stroke-linejoin="round" aria-hidden="true"><path d="M12 3.5v11m0 0 4-4m-4 4-4-4M4.5 17.5v2a1 1 0 0 0 1 1h13a1 1 0 0 0 1-1v-2"/></svg>' +
        "<span>" + esc(c.cta || "下载") + "</span></a>";
    }

    return (
      '<article class="dl' + (isPrimary ? " dl--primary" : "") + ' reveal">' +
      (isPrimary ? '<span class="dl__picked">你的系统</span>' : "") +
      '<div class="dl__head">' +
      '<span class="dl__ico"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" ' +
      'stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
      (DL_ICONS[key] || DL_ICONS.portable) + "</svg></span>" +
      '<span class="dl__label">' + esc(c.label) + "</span>" +
      (c.badge ? '<span class="dl__badge">' + esc(c.badge) + "</span>" : "") +
      "</div>" +
      '<p class="dl__desc">' + esc(c.desc) + "</p>" +
      (meta ? '<div class="dl__meta">' + meta + "</div>" : "") +
      action +
      "</article>"
    );
  }

  function renderDlTabs(os) {
    var host = $("#dlTabs");
    if (!host) return;
    var activeId = dlState.tab || platformIdForOS(os);
    var tabs = [{ id: "all", label: "全部", emoji: "" }].concat(dlPlatforms());
    host.innerHTML =
      '<span class="dl-tabs__lead">按系统筛选</span>' +
      tabs
        .map(function (t) {
          var on = activeId === t.id;
          return (
            '<button class="dl-tab' + (on ? " is-active" : "") + '" type="button" ' +
            'data-dl-tab="' + esc(t.id) + '" aria-pressed="' + (on ? "true" : "false") + '">' +
            (t.emoji ? esc(t.emoji) + " " : "") + esc(t.label) +
            "</button>"
          );
        })
        .join("");

    $$("[data-dl-tab]", host).forEach(function (b) {
      b.addEventListener("click", function () {
        selectDownloadOS(b.getAttribute("data-dl-tab"));
      });
    });
  }

  function renderDownloads() {
    var host = $("#dlGrid");
    var d = dlConfig();
    if (!host || !d) return;

    var os = currentOS();
    renderDlTabs(os);

    var activeTab = dlState.tab || platformIdForOS(os);
    var order = dlOrder();
    var keys = order.filter(function (key) {
      if (activeTab === "all" || !activeTab) return true;
      var c = d[key];
      if (!c) return false;
      return c.platform === activeTab || (c.platform === "any" && activeTab === "source");
    });
    // 任何一个 tab 至少留一张卡片，避免空屏
    if (!keys.length) keys = order.filter(function (key) { return !!d[key]; });

    host.innerHTML = keys
      .map(function (key) { return downloadCardHtml(key, os); })
      .join("");

    // 下载失败兜底：附件可能还没上传
    $$("[data-dl]").forEach(function (a) {
      a.addEventListener("click", function () {
        var key = a.getAttribute("data-dl");
        var conf = d[key];
        if (!conf) return;
        toast("已在新标签打开下载：" + vTag(latestVersion()) + " " + conf.label);
        // 3 秒后仍停留在本页，说明大概率 404，引导去 Releases
        setTimeout(function () {
          if (document.visibilityState === "visible") {
            a.classList.add("is-fallback");
          }
        }, 3000);
      });
    });

    $$("[data-copy-cmd]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var box = btn.parentElement;
        var text = box ? box.querySelector("code").textContent : "";
        copyText(text).then(function () {
          toast("命令已复制，粘到终端即可");
        }).catch(function () {
          toast("复制失败，请手动选中命令");
        });
      });
    });

    var note = $("#dlNote");
    if (note) {
      note.innerHTML =
        "找不到文件？去 " +
        '<a href="' + esc(tpl(d.allReleasesUrl || "")) + '" target="_blank" rel="noopener">Releases 列表</a> 手动挑一个。' +
        (d.requirements ? " · " + esc(d.requirements) : "");
    }

    var steps = $("#stepsGrid");
    if (steps && Array.isArray(CFG.steps)) {
      steps.innerHTML = CFG.steps.map(function (s) {
        return (
          '<div class="step">' +
          '<div class="step__no">' + esc(s.no) + "</div>" +
          '<h3 class="step__title">' + esc(s.title) + "</h3>" +
          '<p class="step__desc">' + esc(s.desc) + "</p>" +
          "</div>"
        );
      }).join("");
    }

    observeReveals(host);
  }

  function copyText(text) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      return navigator.clipboard.writeText(text);
    }
    return new Promise(function (resolve, reject) {
      try {
        var ta = document.createElement("textarea");
        ta.value = text;
        ta.style.position = "fixed";
        ta.style.opacity = "0";
        document.body.appendChild(ta);
        ta.select();
        var ok = document.execCommand("copy");
        document.body.removeChild(ta);
        ok ? resolve() : reject(new Error("copy failed"));
      } catch (e) {
        reject(e);
      }
    });
  }

  /* ------------------------------ 11. FAQ ------------------------------ */
  function renderFaq() {
    var host = $("#faqList");
    if (!host || !Array.isArray(CFG.faq)) return;

    var syntaxHtml = "";
    if (Array.isArray(CFG.syntax) && CFG.syntax.length) {
      syntaxHtml =
        '<div class="syntax">' +
        CFG.syntax.map(function (s) {
          return (
            '<div class="syntax__row"><span class="syntax__tag">' + esc(s.tag) + "</span>" +
            '<span class="syntax__desc">' + esc(s.desc) + "</span></div>"
          );
        }).join("") +
        "</div>";
    }

    host.innerHTML = CFG.faq.map(function (f, i) {
      var open = i === 0;
      return (
        '<div class="acc' + (open ? " is-open" : "") + '">' +
        '<button class="acc__btn" type="button" aria-expanded="' + (open ? "true" : "false") + '" ' +
        'id="faqBtn' + i + '" aria-controls="faqPanel' + i + '">' +
        '<span class="acc__q">' + esc(f.q) + "</span>" +
        '<span class="acc__ico" aria-hidden="true"></span></button>' +
        '<div class="acc__panel" id="faqPanel' + i + '" role="region" aria-labelledby="faqBtn' + i + '">' +
        '<div class="acc__inner"><div class="acc__body">' +
        esc(f.a).replace(/\n/g, "<br />") +
        (f.syntax ? syntaxHtml : "") +
        "</div></div></div></div>"
      );
    }).join("");

    $$(".acc__btn", host).forEach(function (btn) {
      btn.addEventListener("click", function () {
        var acc = btn.parentElement;
        var willOpen = !acc.classList.contains("is-open");
        // 手风琴：同时只开一个
        $$(".acc", host).forEach(function (a) {
          if (a !== acc) {
            a.classList.remove("is-open");
            var b = a.querySelector(".acc__btn");
            if (b) b.setAttribute("aria-expanded", "false");
          }
        });
        acc.classList.toggle("is-open", willOpen);
        btn.setAttribute("aria-expanded", willOpen ? "true" : "false");
      });
    });
  }

  /* ------------------------------ 12. 页脚 ------------------------------ */
  function renderFooter() {
    var f = CFG.footer;
    if (!f) return;

    var blurb = $("#footerBlurb");
    if (blurb) blurb.textContent = f.blurb || "";

    var lic = $("#footerLicense");
    if (lic && CFG.brand && CFG.brand.license) {
      lic.textContent = CFG.brand.license + " License";
    }

    var cols = $("#footerCols");
    if (cols && Array.isArray(f.columns)) {
      cols.innerHTML = f.columns.map(function (c) {
        var links = (c.links || []).map(function (l) {
          var href = tpl(l.href || "#");
          var external = /^https?:/i.test(href);
          return (
            '<a href="' + esc(href) + '"' +
            (external ? ' target="_blank" rel="noopener"' : "") +
            ">" + esc(l.label) + "</a>"
          );
        }).join("");
        return '<div class="footer__col"><h4>' + esc(c.title) + "</h4>" + links + "</div>";
      }).join("");
    }
  }

  /* ------------------------------ 13. Toast / 渐显 ------------------------------ */
  var toastTimer = null;
  function toast(msg) {
    var el = $("#toast");
    if (!el) return;
    el.textContent = msg;
    el.classList.add("is-on");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { el.classList.remove("is-on"); }, 2400);
  }

  var revealObserver = null;
  function observeReveals(scope) {
    var nodes = $$(".reveal", scope || document).filter(function (n) {
      return !n.classList.contains("is-in");
    });
    if (!("IntersectionObserver" in window)) {
      nodes.forEach(function (n) { n.classList.add("is-in"); });
      return;
    }
    if (!revealObserver) {
      revealObserver = new IntersectionObserver(function (entries) {
        entries.forEach(function (entry) {
          if (!entry.isIntersecting) return;
          entry.target.classList.add("is-in");
          revealObserver.unobserve(entry.target);
        });
      }, { rootMargin: "0px 0px -8% 0px", threshold: 0.06 });
    }
    nodes.forEach(function (n) { revealObserver.observe(n); });
  }

  /* ------------------------------ 启动 ------------------------------ */
  function boot() {
    initTheme();
    fillConfigText();
    renderNav();
    initDrawer();
    initScrollState();
    initSpySections();
    initScenes();
    renderCompare();
    renderBento();
    renderVoices();
    initPanelTabs();
    renderReleaseFilters();
    renderTimeline();
    renderRoadmap();
    renderDownloads();
    renderHeroDownload();
    renderFaq();
    renderFooter();
    observeReveals();

    // 页面隐藏时停掉试听，避免回来发现还在响
    document.addEventListener("visibilitychange", function () {
      if (document.hidden && audio && !audio.paused) {
        audio.pause();
        if (activeVoiceId && voiceNodes[activeVoiceId]) {
          var n = voiceNodes[activeVoiceId];
          n.card.classList.remove("is-playing");
          n.btn.querySelector("svg").outerHTML = PLAY_SVG;
          n.btn.setAttribute("aria-label", "试听 " + n.name);
        }
      }
    });

    console.info(
      "%c中文语音工坊 · Doc2Audio  官网 %c" + vTag(latestVersion()),
      "color:#4f46e5;font-weight:700",
      "color:#10b981;font-weight:700"
    );
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }
})();
