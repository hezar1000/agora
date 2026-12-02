// Draw the LaTeX in a poll's text.
//
// A saved poll keeps each formula as <span class="ql-formula" data-value="…">
// with its source as plain text inside (see sanitize_poll_html). This draws
// it with KaTeX where the poll is shown. Without KaTeX the source stays,
// readable as written.
//
// KaTeX runs in its safe default (trust off), so a formula cannot add links
// or HTML; throwOnError false shows a mistyped formula in red instead of
// stopping the rest.
//
// Formulas inside a Quill editor are skipped: Quill draws those itself, and
// redrawing one would break the editor's own markup.
(function () {
  function renderPollFormulas(root) {
    if (!window.katex || !root) return;
    root.querySelectorAll("span.ql-formula[data-value]").forEach(function (el) {
      if (el.closest(".ql-editor")) return;
      try {
        window.katex.render(el.getAttribute("data-value"), el, { throwOnError: false });
      } catch (error) {
        // Leave the source text in place.
      }
    });
  }

  window.renderPollFormulas = renderPollFormulas;
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", function () { renderPollFormulas(document); });
  } else {
    renderPollFormulas(document);
  }
})();
