// Anokos website: the roadmap page. Reads docs/ROADMAP.md and lays it out as milestone cards,
// the "After 1.0.0" list, "Why this order", and one section per milestone with its checklist.
(function () {
  const REPO_DOCS = 'https://github.com/LandonDevAnokos/Anokos/blob/main/docs/';
  const $ = (id) => document.getElementById(id);

  function esc(s) {
    return s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }
  function slugify(text) {
    return text.toLowerCase().replace(/[`*]/g, '').replace(/[^\p{L}\p{N}\s-]/gu, '').trim().replace(/\s+/g, '-');
  }
  // Links in ROADMAP.md are relative to docs/.
  function href(url) {
    if (/^[a-z]+:/i.test(url)) return { url, ext: true };
    if (url.startsWith('#')) return { url };
    const m = url.match(/^manual\/([\w-]+)\.md(?:#(.*))?$/);
    if (m) return { url: 'manual/#' + m[1] + (m[2] ? ':' + m[2] : '') };
    return { url: new URL(url, REPO_DOCS).href, ext: true };
  }
  function inline(src) {
    const codes = [];
    let s = src.replace(/`([^`]+)`/g, (_, c) => { codes.push(c); return '\u0000' + (codes.length - 1) + '\u0000'; });
    s = esc(s);
    s = s.replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, (_, text, url) => {
      const t = href(url.replace(/&amp;/g, '&'));
      return '<a href="' + esc(t.url) + '"' + (t.ext ? ' target="_blank" rel="noopener"' : '') + '>' + text + '</a>';
    });
    s = s.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
    return s.replace(/\u0000(\d+)\u0000/g, (_, i) => '<code>' + esc(codes[i]) + '</code>');
  }
  function splitRow(line) {
    return line.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map((c) => c.trim());
  }
  function statusClass(text) {
    if (/^done/i.test(text)) return 'done';
    if (/^planned/i.test(text)) return 'planned';
    return 'progress';
  }

  // Render a block of markdown lines (paragraphs, lists with checkboxes, tables, quotes).
  function blocks(lines) {
    const out = [];
    let i = 0;
    const LIST = /^(\s*)- (\[( |x)\] )?(.*)$/;
    while (i < lines.length) {
      const line = lines[i];
      if (!line.trim() || /^---\s*$/.test(line)) { i++; continue; }
      if (/^\s*\|/.test(line)) {
        const head = splitRow(line);
        i += 2;
        const rows = [];
        while (i < lines.length && /^\s*\|/.test(lines[i])) rows.push(splitRow(lines[i++]));
        out.push('<div class="table-wrap"><table><thead><tr>' + head.map((h) => '<th>' + inline(h) + '</th>').join('') +
          '</tr></thead><tbody>' + rows.map((r) => '<tr>' + r.map((c) => '<td>' + inline(c) + '</td>').join('') + '</tr>').join('') +
          '</tbody></table></div>');
        continue;
      }
      if (/^>\s?/.test(line)) {
        const buf = [];
        while (i < lines.length && /^>\s?/.test(lines[i])) buf.push(lines[i++].replace(/^>\s?/, ''));
        out.push('<blockquote>' + inline(buf.join(' ')) + '</blockquote>');
        continue;
      }
      if (LIST.test(line)) {
        const items = [];
        while (i < lines.length) {
          const m = lines[i].match(LIST);
          if (m) { items.push({ check: m[2] ? m[3] === 'x' : null, text: m[4] }); i++; continue; }
          if (/^\s+\S/.test(lines[i]) && items.length) { items[items.length - 1].text += ' ' + lines[i].trim(); i++; continue; }
          break;
        }
        const checklist = items.some((it) => it.check !== null);
        out.push('<ul class="' + (checklist ? 'checklist' : 'list') + '">' + items.map((it) =>
          '<li' + (it.check === null ? '' : ' class="' + (it.check ? 'is-done' : 'is-open') + '"') + '>' +
          (it.check === null ? '' : '<span class="box" aria-label="' + (it.check ? 'Done' : 'Not done') + '"></span>') +
          '<span>' + inline(it.text) + '</span></li>').join('') + '</ul>');
        continue;
      }
      const buf = [];
      while (i < lines.length && lines[i].trim() && !LIST.test(lines[i]) && !/^\s*\||^>|^---/.test(lines[i])) buf.push(lines[i++].trim());
      const text = buf.join(' ');
      if (/^\*\*Scope\*\*$/.test(text)) { out.push('<h4 class="scope">Scope</h4>'); continue; }
      if (/^\*\*Status: [^*]+\*\*$/.test(text)) continue; // a bare status line; shown in the milestone header
      if (/^\*\*Done when\*\*/.test(text)) {
        out.push('<div class="done-when"><span>Done when</span><p>' + inline(text.replace(/^\*\*Done when\*\*\s*/, '')) + '</p></div>');
        continue;
      }
      out.push('<p>' + inline(text) + '</p>');
    }
    return out.join('\n');
  }

  function parse(md) {
    const lines = md.replace(/\r\n?/g, '\n').split('\n');
    const doc = { intro: [], table: [], sections: {}, milestones: [] };
    let i = 0;
    // Intro paragraphs up to the table
    let para = [];
    for (; i < lines.length && !/^\s*\|/.test(lines[i]); i++) {
      const l = lines[i];
      if (/^#\s/.test(l)) continue;
      if (!l.trim()) { if (para.length) doc.intro.push(para.join(' ')); para = []; } else para.push(l.trim());
    }
    if (para.length) doc.intro.push(para.join(' '));
    // Status table
    i += 2;
    for (; i < lines.length && /^\s*\|/.test(lines[i]); i++) {
      const [num, title, status] = splitRow(lines[i]);
      const m = title.match(/\[([^\]]+)\]\(#([^)]+)\)/);
      doc.table.push({ num, title: m ? m[1] : title, id: m ? m[2] : '', status });
    }
    // ### sections and ## milestones
    let cur = null;
    for (; i < lines.length; i++) {
      const l = lines[i];
      let m;
      if ((m = l.match(/^###\s+(.*)$/))) { cur = { title: m[1], lines: [] }; doc.sections[m[1]] = cur; continue; }
      if ((m = l.match(/^##\s+Milestone\s+(\d+):\s+(.*)$/))) {
        cur = { num: m[1], title: m[2], id: slugify('Milestone ' + m[1] + ' ' + m[2]), lines: [] };
        doc.milestones.push(cur);
        continue;
      }
      if (/^##\s/.test(l)) { cur = null; continue; }
      if (cur) cur.lines.push(l);
    }
    for (const ms of doc.milestones) {
      const body = ms.lines.join('\n');
      ms.done = (body.match(/^\s*- \[x\]/gm) || []).length;
      ms.total = ms.done + (body.match(/^\s*- \[ \]/gm) || []).length;
      const row = doc.table.find((r) => r.num === ms.num);
      ms.status = row ? row.status : '';
    }
    return doc;
  }

  function progress(ms) {
    const pct = ms.total ? Math.round((ms.done / ms.total) * 100) : 0;
    return '<div class="progress" role="img" aria-label="' + ms.done + ' of ' + ms.total + ' done">' +
      '<div class="bar"><i style="width:' + pct + '%"></i></div><span>' + ms.done + ' of ' + ms.total + '</span></div>';
  }

  function render(doc) {
    $('lead').innerHTML = doc.intro.slice(0, 2).map(inline).join(' ');
    $('releaseNote').innerHTML = doc.intro.slice(2).map((p) => '<p>' + inline(p) + '</p>').join('');

    $('cards').innerHTML = doc.milestones.map((ms) => {
      const cls = statusClass(ms.status);
      return '<a class="ms-card reveal ms-' + cls + '" href="#' + ms.id + '">' +
        '<span class="ms-num">' + String(ms.num).padStart(2, '0') + '</span>' +
        '<h3>' + inline(ms.title) + '</h3>' +
        '<p class="pill pill-' + cls + '">' + inline(ms.status) + '</p>' + progress(ms) + '</a>';
    }).join('');

    const after = doc.sections['After 1.0.0'];
    if (after) {
      const firstList = after.lines.findIndex((l) => /^- /.test(l));
      $('afterIntro').innerHTML = blocks(after.lines.slice(0, firstList));
      const items = [];
      for (const l of after.lines.slice(firstList)) {
        if (/^- /.test(l)) items.push(l.slice(2));
        else if (l.trim() && !/^---/.test(l) && items.length) items[items.length - 1] += ' ' + l.trim();
      }
      $('after').innerHTML = items.map((t, k) => '<li class="reveal"><span class="after-n">' + (k + 1) + '</span><p>' + inline(t) + '</p></li>').join('');
    }

    const why = doc.sections['Why this order'];
    if (why) {
      const items = [];
      for (const l of why.lines) {
        if (/^- /.test(l)) items.push(l.slice(2));
        else if (l.trim() && !/^---/.test(l) && items.length) items[items.length - 1] += ' ' + l.trim();
      }
      $('why').innerHTML = items.map((t) => '<li class="reveal"><p>' + inline(t) + '</p></li>').join('');
    }

    $('details').innerHTML = doc.milestones.map((ms) => {
      const cls = statusClass(ms.status);
      return '<section class="ms-detail reveal" id="' + ms.id + '">' +
        '<div class="ms-head"><span class="ms-num">' + String(ms.num).padStart(2, '0') + '</span>' +
        '<h3>' + inline(ms.title) + '</h3><p class="pill pill-' + cls + '">' + inline(ms.status) + '</p>' + progress(ms) + '</div>' +
        '<div class="ms-body">' + blocks(ms.lines) + '</div></section>';
    }).join('');

    observeReveal();
    if (location.hash) {
      const target = document.getElementById(decodeURIComponent(location.hash.slice(1)));
      if (target) target.scrollIntoView();
    }
  }

  function observeReveal() {
    const els = document.querySelectorAll('.reveal:not(.is-in)');
    if (!('IntersectionObserver' in window)) { els.forEach((el) => el.classList.add('is-in')); return; }
    const io = new IntersectionObserver((entries) => {
      for (const e of entries) if (e.isIntersecting) { e.target.classList.add('is-in'); io.unobserve(e.target); }
    }, { rootMargin: '0px 0px -8% 0px', threshold: 0.05 });
    els.forEach((el) => io.observe(el));
  }

  document.addEventListener('DOMContentLoaded', async () => {
    try {
      const r = await fetch('ROADMAP.md', { cache: 'no-cache' });
      if (!r.ok) throw new Error(r.status + ' ' + r.statusText);
      render(parse(await r.text()));
    } catch (e) {
      $('cards').innerHTML = '<p class="load-error">Couldn\'t load the roadmap (' + esc(e.message) + '). ' +
        'Read <a href="' + REPO_DOCS + 'ROADMAP.md">ROADMAP.md on GitHub</a>, or serve the site with ' +
        '<code>python -m http.server --directory docs</code>.</p>';
      observeReveal();
    }
  });
})();
