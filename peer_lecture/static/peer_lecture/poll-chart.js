// One chart for every poll's results: live, final, and past runs.
//
// Options run along the bottom and counts go up (vertical bars). Each bar
// carries its count and share above it, so the numbers read without hovering;
// hovering gives the same in a tooltip. A correct answer is green AND marked
// with a check in its label, so it never rests on colour alone. In a
// participation poll each bar takes its list's colour.
//
// Colours were checked with the dataviz palette validator (light and dark,
// including colour-vision deficiency). The list colours are the app's own,
// except yellow, stepped slightly so red and yellow stay apart next to each
// other.
(function () {
  "use strict";

  const PALETTE = {
    light: {
      bar: "#3d63dd",
      correct: "#18794e",
      lists: { green: "#1d7a4a", blue: "#2457b8", red: "#c0362c", yellow: "#c08a1c" },
    },
    dark: {
      bar: "#6f8ff0",
      correct: "#38a874",
      lists: { green: "#2f9e63", blue: "#4a7fe0", red: "#de5a50", yellow: "#b99a2a" },
    },
  };

  const CHECK = "\u2713 ";

  function theme() {
    const dark = document.documentElement.getAttribute("data-bs-theme") === "dark";
    const css = getComputedStyle(document.documentElement);
    const token = (name, fallback) => (css.getPropertyValue(name) || "").trim() || fallback;
    return {
      palette: dark ? PALETTE.dark : PALETTE.light,
      text: token("--agora-text", dark ? "#e8ebf1" : "#161b26"),
      text2: token("--agora-text-2", dark ? "#b3bac7" : "#4b5466"),
      text3: token("--agora-text-3", dark ? "#8a93a3" : "#6b7385"),
      grid: token("--agora-border", dark ? "#272d38" : "#e3e6eb"),
      surface: token("--agora-surface", dark ? "#161a21" : "#ffffff"),
      font: token("--agora-font", "system-ui, sans-serif"),
    };
  }

  function norm(value) {
    return String(value ?? "").trim();
  }

  // Break a long option onto lines of about `width` characters.
  function wrap(label, width) {
    const words = String(label).split(/\s+/);
    const lines = [];
    let line = "";
    words.forEach((word) => {
      if (line && (line + " " + word).length > width) {
        lines.push(line);
        line = word;
      } else {
        line = line ? line + " " + word : word;
      }
    });
    if (line) lines.push(line);
    return lines.length > 1 ? lines : lines[0] || "";
  }

  function model(results) {
    const labels = Object.keys(results.results || {});
    const counts = Object.values(results.results || {}).map((value) =>
      value && typeof value === "object" && "count" in value ? value.count : Number(value) || 0
    );
    const answered = Number(results.respondents) || counts.reduce((a, b) => a + b, 0);
    const correctRaw = Array.isArray(results.answer) ? results.answer : results.answer ? [results.answer] : [];
    const correct = new Set(results.poll_type === "list" ? [] : correctRaw.map(norm));
    const listColours = results.poll_type === "list" && Array.isArray(results.list_colors) ? results.list_colors : null;
    return { labels, counts, answered, correct, listColours };
  }

  function colours(m, t) {
    return m.labels.map((label, index) => {
      if (m.listColours) return t.palette.lists[m.listColours[index]] || t.palette.bar;
      return m.correct.has(norm(label)) ? t.palette.correct : t.palette.bar;
    });
  }

  function share(count, answered) {
    return answered ? Math.round((count / answered) * 100) : 0;
  }

  function describe(m) {
    const parts = m.labels.map((label, index) => {
      const mark = m.correct.has(norm(label)) ? " (correct)" : "";
      return `${label}${mark}: ${m.counts[index]} (${share(m.counts[index], m.answered)}%)`;
    });
    return `Poll results, ${m.answered} answered. ` + parts.join("; ");
  }

  // Paint the page's surface behind the chart, so a downloaded PNG is not
  // dark text on transparency.
  const surfacePlugin = {
    id: "agoraSurface",
    beforeDraw(chart) {
      const { ctx, width, height } = chart;
      ctx.save();
      ctx.globalCompositeOperation = "destination-over";
      ctx.fillStyle = chart.$agora.theme.surface;
      ctx.fillRect(0, 0, width, height);
      ctx.restore();
    },
  };

  // The count, then its share in brackets, above each bar: "41 (63%)".
  const valuePlugin = {
    id: "agoraValues",
    afterDatasetsDraw(chart) {
      const { ctx } = chart;
      const { model: m, theme: t } = chart.$agora;
      const meta = chart.getDatasetMeta(0);
      ctx.save();
      ctx.textAlign = "center";
      ctx.textBaseline = "bottom";
      meta.data.forEach((bar, index) => {
        const count = m.counts[index];
        ctx.fillStyle = t.text;
        ctx.font = `600 13px ${t.font}`;
        const pct = `(${share(count, m.answered)}%)`;
        const countText = String(count);
        const gap = 4;
        const countWidth = ctx.measureText(countText).width;
        ctx.font = `500 12px ${t.font}`;
        const pctWidth = ctx.measureText(pct).width;
        const total = countWidth + gap + pctWidth;
        const left = bar.x - total / 2;
        const y = bar.y - 6;
        ctx.textAlign = "left";
        ctx.font = `600 13px ${t.font}`;
        ctx.fillStyle = t.text;
        ctx.fillText(countText, left, y);
        ctx.font = `500 12px ${t.font}`;
        ctx.fillStyle = t.text3;
        ctx.fillText(pct, left + countWidth + gap, y);
      });
      ctx.restore();
    },
  };

  function suggestedMax(m) {
    return Math.max(1, Math.ceil(Math.max(0, ...m.counts) * 1.15));
  }

  // Callbacks read `state`, which render() keeps current, so the options
  // object can stay in place while the chart updates.
  function options(state) {
    const t = state.theme;
    return {
      responsive: true,
      maintainAspectRatio: false,
      animation: { duration: 250 },
      layout: { padding: { top: 24, right: 8, left: 4 } },
      scales: {
        x: {
          grid: { display: false },
          border: { color: t.grid },
          ticks: {
            color: t.text2,
            font: { family: t.font, size: 13, weight: "500" },
            maxRotation: 0,
            autoSkip: false,
            callback(value, index) {
              const m = state.model;
              const label = m.labels[index];
              const mark = m.correct.has(norm(label)) ? CHECK : "";
              return wrap(mark + label, 16);
            },
          },
        },
        y: {
          beginAtZero: true,
          suggestedMax: suggestedMax(state.model),
          border: { display: false },
          grid: { color: t.grid, drawTicks: false },
          ticks: {
            color: t.text3,
            font: { family: t.font, size: 12 },
            precision: 0,
            padding: 8,
            maxTicksLimit: 6,
          },
        },
      },
      plugins: {
        legend: { display: false },
        tooltip: {
          backgroundColor: t.surface,
          borderColor: t.grid,
          borderWidth: 1,
          titleColor: t.text,
          bodyColor: t.text2,
          titleFont: { family: t.font, size: 13, weight: "600" },
          bodyFont: { family: t.font, size: 12 },
          padding: 10,
          cornerRadius: 8,
          displayColors: false,
          callbacks: {
            title(items) {
              const m = state.model;
              const label = m.labels[items[0].dataIndex];
              return (m.correct.has(norm(label)) ? CHECK : "") + label;
            },
            label(item) {
              const m = state.model;
              const count = m.counts[item.dataIndex];
              const word = count === 1 ? "response" : "responses";
              return `${count} ${word} \u00b7 ${share(count, m.answered)}% of ${m.answered} answered`;
            },
          },
        },
      },
    };
  }

  function dataset(m, t) {
    return {
      data: m.counts,
      backgroundColor: colours(m, t),
      hoverBackgroundColor: colours(m, t),
      borderRadius: { topLeft: 4, topRight: 4 },
      borderSkipped: "bottom",
      maxBarThickness: 64,
      categoryPercentage: 0.72,
      barPercentage: 0.92,
      minBarLength: 2,
    };
  }

  // What the chart shows, as one string: equal means nothing to redraw.
  function signature(m, t) {
    return JSON.stringify([m.labels, m.counts, m.answered, [...m.correct], m.listColours, t.text, t.palette.bar]);
  }

  // Draw `results` on `canvas`, or update the chart already there.
  //
  // Live results arrive after every answer and on a slow backup timer.
  // Unchanged results leave the chart alone, and changed ones move each bar
  // from its old height to its new one. Replacing the dataset instead made
  // every bar regrow from zero on each refresh, so the chart jumped.
  // An anonymous poll withholds its counts until enough have answered: the
  // chart's space says so instead.
  function note(canvas, text) {
    const box = canvas.parentElement;
    let el = box && box.querySelector(".poll-chart__note");
    if (!text) {
      if (el) el.hidden = true;
      canvas.style.display = "";
      return;
    }
    if (!el && box) {
      el = document.createElement("p");
      el.className = "poll-chart__note";
      el.setAttribute("role", "status");
      box.appendChild(el);
    }
    if (el) {
      el.textContent = text;
      el.hidden = false;
    }
    canvas.style.display = "none";
  }

  function render(canvas, results) {
    if (!canvas || !results || !window.Chart) return null;
    if (results.withheld) {
      const existing = window.Chart.getChart(canvas);
      if (existing) existing.destroy();
      const minimum = Number(results.minimum) || 3;
      const so = Number(results.respondents) || 0;
      note(canvas, `Answers are anonymous. Results appear once ${minimum} students have answered (${so} so far).`);
      return null;
    }
    note(canvas, null);
    if (!results.results) return null;
    const m = model(results);
    const t = theme();
    const sig = signature(m, t);
    canvas.setAttribute("role", "img");
    canvas.setAttribute("aria-label", describe(m));

    let chart = window.Chart.getChart(canvas);
    const state = chart && chart.$agora;
    if (state) {
      state.results = results;
      if (state.sig === sig) return chart;
      const themeChanged = state.theme.text !== t.text || state.theme.palette !== t.palette;
      state.model = m;
      state.theme = t;
      state.sig = sig;
      const ds = chart.data.datasets[0];
      const fill = colours(m, t);
      chart.data.labels = m.labels;
      ds.data = m.counts.slice();
      ds.backgroundColor = fill;
      ds.hoverBackgroundColor = fill;
      if (themeChanged) {
        chart.options = options(state);
      } else {
        chart.options.scales.y.suggestedMax = suggestedMax(m);
      }
      chart.update();
      return chart;
    }
    if (chart) chart.destroy();
    const fresh = { model: m, theme: t, results, sig };
    chart = new window.Chart(canvas.getContext("2d"), {
      type: "bar",
      data: { labels: m.labels, datasets: [dataset(m, t)] },
      options: options(fresh),
      plugins: [surfacePlugin, valuePlugin],
    });
    chart.$agora = fresh;
    return chart;
  }

  // Follow the light/dark switch: redraw every poll chart in its new colours.
  new MutationObserver(() => {
    document.querySelectorAll("canvas").forEach((canvas) => {
      const chart = window.Chart && window.Chart.getChart(canvas);
      if (chart && chart.$agora) render(canvas, chart.$agora.results);
    });
  }).observe(document.documentElement, { attributes: true, attributeFilter: ["data-bs-theme"] });

  window.PollChart = { render };
})();
