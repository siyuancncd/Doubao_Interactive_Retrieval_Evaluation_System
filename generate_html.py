#!/usr/bin/env python3
"""将 eval_results.jsonl 生成交互式 HTML 报告"""

import json
from pathlib import Path

JSONL_PATH = Path(__file__).parent / "eval_results" / "eval_results.jsonl"
OUTPUT_PATH = Path(__file__).parent / "eval_report.html"


def load_records():
    records = []
    with open(JSONL_PATH) as f:
        for line in f:
            if line.strip():
                records.append(json.loads(line))
    return records


def compute_summary(records):
    total = len(records)
    hit = sum(1 for r in records if r.get("matched"))
    total_rounds = sum(len(r["rounds"]) for r in records)
    avg_rcr = sum(r.get("avg_round_compliance", 0) or 0 for r in records) / total if total else 0
    avg_time = sum(r.get("total_seconds", 0) or 0 for r in records) / total if total else 0
    return {
        "total": total,
        "hit": hit,
        "hit_rate": hit / total if total else 0,
        "total_rounds": total_rounds,
        "avg_rcr": avg_rcr,
        "avg_time": avg_time,
    }


def generate_html(records):
    summary = compute_summary(records)
    records_json = json.dumps(records, ensure_ascii=False)

    html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>豆包商品检索评估报告</title>
<style>
* {{ margin: 0; padding: 0; box-sizing: border-box; }}
body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; background: #f5f7fa; color: #333; }}
.header {{ background: linear-gradient(135deg, #667eea 0%, #764ba2 100%); color: white; padding: 2rem; text-align: center; }}
.header h1 {{ font-size: 1.8rem; margin-bottom: 0.5rem; }}
.header p {{ opacity: 0.9; }}
.summary {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 1rem; padding: 1.5rem 2rem; max-width: 1200px; margin: -2rem auto 0; position: relative; }}
.card {{ background: white; border-radius: 12px; padding: 1.2rem; text-align: center; box-shadow: 0 2px 12px rgba(0,0,0,0.08); }}
.card .value {{ font-size: 1.8rem; font-weight: 700; color: #667eea; }}
.card .label {{ font-size: 0.85rem; color: #666; margin-top: 0.3rem; }}
.container {{ max-width: 1200px; margin: 2rem auto; padding: 0 1.5rem; }}
.filters {{ display: flex; gap: 1rem; margin-bottom: 1rem; flex-wrap: wrap; align-items: center; }}
.filters select, .filters input {{ padding: 0.5rem 0.8rem; border: 1px solid #ddd; border-radius: 8px; font-size: 0.9rem; }}
.filters input {{ width: 200px; }}
table {{ width: 100%; border-collapse: collapse; background: white; border-radius: 12px; overflow: hidden; box-shadow: 0 2px 12px rgba(0,0,0,0.06); }}
thead {{ background: #f8f9fc; }}
th {{ padding: 0.8rem 1rem; text-align: left; font-weight: 600; font-size: 0.85rem; color: #555; border-bottom: 2px solid #e8e8e8; cursor: pointer; user-select: none; }}
th:hover {{ background: #eef; }}
td {{ padding: 0.7rem 1rem; border-bottom: 1px solid #f0f0f0; font-size: 0.88rem; }}
tr:hover {{ background: #f8f9ff; }}
tr.expanded {{ background: #f0f4ff; }}
.badge {{ display: inline-block; padding: 0.2rem 0.6rem; border-radius: 20px; font-size: 0.75rem; font-weight: 600; }}
.badge-hit {{ background: #d4edda; color: #155724; }}
.badge-miss {{ background: #f8d7da; color: #721c24; }}
.rcr-bar {{ display: inline-block; width: 60px; height: 8px; background: #eee; border-radius: 4px; overflow: hidden; vertical-align: middle; margin-right: 6px; }}
.rcr-bar-fill {{ height: 100%; border-radius: 4px; }}
.detail-row {{ display: none; }}
.detail-row.show {{ display: table-row; }}
.detail-cell {{ padding: 1rem 1.5rem; background: #fafbff; }}
.round-card {{ background: white; border: 1px solid #e8e8e8; border-radius: 8px; padding: 1rem; margin-bottom: 0.8rem; }}
.round-header {{ display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.5rem; }}
.round-header h4 {{ font-size: 0.9rem; color: #444; }}
.msg {{ margin: 0.4rem 0; padding: 0.6rem 0.8rem; border-radius: 8px; font-size: 0.85rem; line-height: 1.5; white-space: pre-wrap; word-break: break-word; }}
.msg-user {{ background: #e3f2fd; border-left: 3px solid #2196f3; }}
.msg-bot {{ background: #f1f8e9; border-left: 3px solid #4caf50; position: relative; }}
.msg-bot .msg-content {{ max-height: 200px; overflow: hidden; transition: max-height 0.3s ease; }}
.msg-bot .msg-content.expanded {{ max-height: none; }}
.msg-toggle {{ display: inline-block; margin-top: 0.4rem; color: #4caf50; cursor: pointer; font-size: 0.8rem; font-weight: 600; user-select: none; }}
.msg-toggle:hover {{ text-decoration: underline; }}
.msg-label {{ font-size: 0.75rem; font-weight: 600; color: #666; margin-bottom: 0.2rem; }}
.compliance-detail {{ font-size: 0.8rem; color: #888; margin-top: 0.4rem; }}
.sort-icon {{ font-size: 0.7rem; margin-left: 4px; }}
footer {{ text-align: center; padding: 2rem; color: #999; font-size: 0.8rem; }}
</style>
</head>
<body>

<div class="header">
  <h1>豆包商品检索评估报告</h1>
  <p>100 个目标商品 · 最多 5 轮追问 · {summary['total_rounds']} 轮对话</p>
</div>

<div class="summary">
  <div class="card"><div class="value">{summary['total']}</div><div class="label">评估商品数</div></div>
  <div class="card"><div class="value">{summary['hit']}</div><div class="label">命中商品</div></div>
  <div class="card"><div class="value">{summary['hit_rate']:.1%}</div><div class="label">命中率</div></div>
  <div class="card"><div class="value">{summary['avg_rcr']:.1%}</div><div class="label">平均 RCR</div></div>
  <div class="card"><div class="value">{summary['avg_time']:.1f}s</div><div class="label">平均耗时</div></div>
  <div class="card"><div class="value">{summary['total_rounds']}</div><div class="label">总对话轮数</div></div>
</div>

<div class="container">
  <div class="filters">
    <select id="filterCategory"><option value="">全部类目</option></select>
    <select id="filterMatched">
      <option value="">全部状态</option>
      <option value="hit">命中</option>
      <option value="miss">未命中</option>
    </select>
    <input type="text" id="filterSearch" placeholder="搜索商品名称/品牌...">
  </div>

  <table>
    <thead>
      <tr>
        <th data-sort="product_idx"># <span class="sort-icon"></span></th>
        <th data-sort="full_name">商品名称 <span class="sort-icon"></span></th>
        <th data-sort="category">类目 <span class="sort-icon"></span></th>
        <th data-sort="brand">品牌 <span class="sort-icon"></span></th>
        <th data-sort="matched">命中 <span class="sort-icon"></span></th>
        <th data-sort="hit_round">命中轮 <span class="sort-icon"></span></th>
        <th data-sort="avg_round_compliance">RCR <span class="sort-icon"></span></th>
        <th data-sort="total_seconds">耗时 <span class="sort-icon"></span></th>
        <th>轮数</th>
      </tr>
    </thead>
    <tbody id="tableBody"></tbody>
  </table>
</div>

<footer>Generated from eval_results.jsonl</footer>

<script>
const records = {records_json};

// 填充类目筛选
const categories = [...new Set(records.map(r => r.category).filter(Boolean))].sort();
const catSelect = document.getElementById('filterCategory');
categories.forEach(c => {{
  const opt = document.createElement('option');
  opt.value = c; opt.textContent = c;
  catSelect.appendChild(opt);
}});

let sortKey = 'product_idx', sortAsc = true;

function rcrColor(v) {{
  if (v >= 0.9) return '#4caf50';
  if (v >= 0.7) return '#ff9800';
  return '#f44336';
}}

function renderTable() {{
  const catFilter = document.getElementById('filterCategory').value;
  const matchFilter = document.getElementById('filterMatched').value;
  const search = document.getElementById('filterSearch').value.toLowerCase();

  let filtered = records.filter(r => {{
    if (catFilter && r.category !== catFilter) return false;
    if (matchFilter === 'hit' && !r.matched) return false;
    if (matchFilter === 'miss' && r.matched) return false;
    if (search && !(r.full_name || '').toLowerCase().includes(search) && !(r.brand || '').toLowerCase().includes(search)) return false;
    return true;
  }});

  filtered.sort((a, b) => {{
    let va = a[sortKey], vb = b[sortKey];
    if (va == null) va = 0; if (vb == null) vb = 0;
    if (typeof va === 'string') return sortAsc ? va.localeCompare(vb) : vb.localeCompare(va);
    return sortAsc ? va - vb : vb - va;
  }});

  const tbody = document.getElementById('tableBody');
  tbody.innerHTML = '';

  filtered.forEach(r => {{
    const rcr = r.avg_round_compliance || 0;
    const tr = document.createElement('tr');
    tr.style.cursor = 'pointer';
    tr.innerHTML = `
      <td>${{r.product_idx}}</td>
      <td style="max-width:200px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="${{(r.full_name||'').replace(/"/g,'&quot;')}}">${{r.full_name || '-'}}</td>
      <td>${{r.category || '-'}}</td>
      <td>${{r.brand || '-'}}</td>
      <td><span class="badge ${{r.matched ? 'badge-hit' : 'badge-miss'}}">${{r.matched ? '命中' : '未命中'}}</span></td>
      <td>${{r.hit_round || '-'}}</td>
      <td>
        <span class="rcr-bar"><span class="rcr-bar-fill" style="width:${{rcr*100}}%;background:${{rcrColor(rcr)}}"></span></span>
        ${{(rcr*100).toFixed(0)}}%
      </td>
      <td>${{(r.total_seconds||0).toFixed(1)}}s</td>
      <td>${{r.rounds.length}}</td>
    `;

    const detailTr = document.createElement('tr');
    detailTr.className = 'detail-row';
    const detailTd = document.createElement('td');
    detailTd.colSpan = 9;
    detailTd.className = 'detail-cell';
    detailTd.innerHTML = renderRounds(r);
    detailTr.appendChild(detailTd);

    tr.addEventListener('click', () => {{
      const isShown = detailTr.classList.contains('show');
      document.querySelectorAll('.detail-row.show').forEach(el => el.classList.remove('show'));
      document.querySelectorAll('tr.expanded').forEach(el => el.classList.remove('expanded'));
      if (!isShown) {{
        detailTr.classList.add('show');
        tr.classList.add('expanded');
      }}
    }});

    tbody.appendChild(tr);
    tbody.appendChild(detailTr);
  }});
}}

function renderRounds(record) {{
  return record.rounds.map(rd => {{
    const rcr = rd.round_compliance || 0;
    return `
      <div class="round-card">
        <div class="round-header">
          <h4>第 ${{rd.round_num}} 轮 ${{rd.matched ? '✅ 命中' : ''}}</h4>
          <div>
            <span class="rcr-bar"><span class="rcr-bar-fill" style="width:${{rcr*100}}%;background:${{rcrColor(rcr)}}"></span></span>
            RCR ${{(rcr*100).toFixed(0)}}%
            <span style="color:#999;margin-left:8px">${{(rd.duration_seconds||0).toFixed(1)}}s</span>
          </div>
        </div>
        <div class="msg msg-user"><div class="msg-label">👤 用户</div>${{escapeHtml(rd.user_text || '')}}</div>
        <div class="msg msg-bot">
          <div class="msg-label">🤖 豆包（${{(rd.reply_text||'').length}}字）</div>
          <div class="msg-content" id="bot-${{record.product_idx}}-${{rd.round_num}}">${{escapeHtml(rd.reply_text || '')}}</div>
          ${{(rd.reply_text||'').length > 300 ? `<span class="msg-toggle" onclick="toggleMsg('bot-${{record.product_idx}}-${{rd.round_num}}', this)">⏬ 展开全文</span>` : ''}}
        </div>
        ${{rd.round_compliance_detail ? `<div class="compliance-detail">📋 ${{escapeHtml(rd.round_compliance_detail)}}</div>` : ''}}
      </div>
    `;
  }}).join('');
}}

function escapeHtml(text) {{
  const div = document.createElement('div');
  div.textContent = text;
  return div.innerHTML;
}}

function toggleMsg(id, btn) {{
  const el = document.getElementById(id);
  if (!el) return;
  const isExpanded = el.classList.contains('expanded');
  if (isExpanded) {{
    el.classList.remove('expanded');
    btn.textContent = '⏬ 展开全文';
  }} else {{
    el.classList.add('expanded');
    btn.textContent = '⏫ 收起';
  }}
}}

// 排序
document.querySelectorAll('th[data-sort]').forEach(th => {{
  th.addEventListener('click', () => {{
    const key = th.dataset.sort;
    if (sortKey === key) sortAsc = !sortAsc;
    else {{ sortKey = key; sortAsc = true; }}
    document.querySelectorAll('.sort-icon').forEach(s => s.textContent = '');
    th.querySelector('.sort-icon').textContent = sortAsc ? '▲' : '▼';
    renderTable();
  }});
}});

// 筛选
document.getElementById('filterCategory').addEventListener('change', renderTable);
document.getElementById('filterMatched').addEventListener('change', renderTable);
document.getElementById('filterSearch').addEventListener('input', renderTable);

renderTable();
</script>
</body>
</html>"""
    return html


def main():
    records = load_records()
    html = generate_html(records)
    OUTPUT_PATH.write_text(html, encoding="utf-8")
    print(f"✓ HTML 报告已生成: {OUTPUT_PATH}")
    print(f"  打开方式: open {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
