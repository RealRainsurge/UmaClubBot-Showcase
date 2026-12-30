"""Create a standalone club-management demo from the actual report examples."""
import json
from pathlib import Path
HERE=Path(__file__).resolve().parent
TEMPLATE=r"""<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>UmaClubBot club management demo</title>
<style>
:root{font-family:Arial,"Segoe UI","Segoe UI Emoji",sans-serif;background:#313338;color:#dbdee1;color-scheme:dark;font-size:16px}
*{box-sizing:border-box}body{margin:0;padding:24px;max-width:1120px;margin:auto}
h1{font-size:25px;color:#f2f3f5;margin:0 0 9px}h2{font-size:18px;color:#f2f3f5;margin:18px 0 10px}p{margin:0 0 12px;line-height:1.45}
.small{font-size:13px;color:#b5bac1}.grid{display:grid;grid-template-columns:minmax(350px,1.2fr) minmax(300px,1fr);gap:25px;align-items:start}.toolbar{display:flex;align-items:center;flex-wrap:wrap;gap:10px;margin:15px 0}button,select{font:inherit}select{background:#383a40;color:#f2f3f5;border:1px solid #4e5058;border-radius:4px;padding:9px 12px;cursor:pointer}
.goals{display:flex;gap:16px;margin:0 0 18px;border-bottom:1px solid #4e5058;padding-bottom:12px;flex-wrap:wrap}.goal{font-size:14px}.goal strong{display:block;font-size:18px;color:#f2f3f5;padding-top:3px}
.table-wrap{overflow:auto}table{border-collapse:collapse;min-width:100%;font-size:14px}th,td{border-bottom:1px solid #4e5058;padding:9px 8px;text-align:left;white-space:nowrap}th{color:#f2f3f5;font-size:13px}.status{font-weight:bold;font-size:12px;padding:4px 7px;border-radius:3px;display:inline-block}.PASS{color:#b5f3bd;background:#254f34}.WARNING{color:#fee8a3;background:#5d4b21}.STRIKE{color:#ffb6b7;background:#603236}
.sender{font-size:15px;font-weight:600;color:#f2f3f5;margin:8px 0}.tag{font-size:10px;font-weight:bold;background:#5865f2;color:#fff;padding:2px 4px;border-radius:3px;margin-left:4px;vertical-align:1px}
.embed{background:#2b2d31;border-radius:4px;border-left:4px solid;max-width:520px;padding:12px 15px 14px;font-size:14px;line-height:1.45;overflow-wrap:anywhere}.etitle{font-weight:700;color:#f2f3f5;font-size:16px;margin-bottom:8px}.fields{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));column-gap:10px}.field{grid-column:1/-1;margin-top:12px}.field.inline{grid-column:span 1}.fieldname{font-weight:700;color:#f2f3f5;margin-bottom:3px}.footer{font-size:12px;color:#b5bac1;margin-top:12px}.flag{padding:10px;margin:12px 0;background:#2b2d31;border-left:3px solid #f23f42;border-radius:3px;font-size:14px}
@media(max-width:790px){body{padding:15px}.grid{grid-template-columns:1fr;gap:14px}}
</style>
<h1>UmaClubBot: club management demo</h1>
<p>Club leaders can set weekly fan goals. Pick a policy below to see how the bot classifies six fictional members and generates the weekly Discord report.</p>
<p class="small">All four examples were generated using the actual Python quota and reporting functions. This file is an offline demonstration, not access to a live club.</p>
<div class="toolbar"><label for="policy">Club activity policy:</label><select id="policy"></select></div>
<div class="grid">
<section>
<div class="goals"><div class="goal">Full pass goal<strong id="pass"></strong></div><div class="goal">Warning threshold<strong id="warning"></strong></div></div>
<h2>Member activity</h2>
<div class="table-wrap"><table>
<thead><tr><th>Member</th><th>Previous week</th><th>Current week</th><th>Current status</th></tr></thead>
<tbody id="members"></tbody>
</table></div>
<p id="flagged" class="flag" aria-live="polite"></p>
<p class="small">A strike is recorded when a member misses the warning threshold. In this example, two consecutive strikes flag a member for officer review. A flag does not remove anyone automatically.</p>
</section>
<section>
<h2>Generated weekly report</h2>
<div class="sender">Tazuna Bot <span class="tag">APP</span></div><div id="report"></div>
</section>
</div>
<script id="data" type="application/json">__DATA__</script>
<script>
const cases=JSON.parse(document.getElementById('data').textContent);
const esc=s=>String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
const md=s=>esc(s||'').replace(/\*\*([^*]+)\*\*/g,'<strong>$1</strong>').replace(/\n/g,'<br>');
const number=n=>n.toLocaleString('en-US');
const policy=document.getElementById('policy');cases.forEach((p,i)=>{const o=document.createElement('option');o.value=String(i);o.textContent=p.name;policy.append(o)});
policy.value='1';
function render(){const p=cases[Number(policy.value)],e=p.embed;
document.querySelector('#pass').textContent=number(p.pass_quota)+' fans';document.querySelector('#warning').textContent=number(p.warning_quota)+' fans';
document.querySelector('#members').innerHTML=p.members.map(m=>'<tr><td>'+esc(m.name)+'</td><td>'+number(m.previous)+'</td><td>'+number(m.current)+'</td><td><span class="status '+esc(m.status)+'">'+esc(m.status)+'</span></td></tr>').join('');
document.querySelector('#flagged').textContent=p.flagged.length?'Flagged for review: '+p.flagged.join(', '):'No member is flagged for review.';
document.querySelector('#report').innerHTML='<div class="embed" style="border-color:#'+e.color.toString(16).padStart(6,'0')+'"><div class="etitle">'+md(e.title)+'</div>'+(e.description?md(e.description):'')+'<div class="fields">'+(e.fields||[]).map(f=>'<div class="field'+(f.inline?' inline':'')+'"><div class="fieldname">'+md(f.name)+'</div>'+md(f.value)+'</div>').join('')+'</div>'+(e.footer?'<div class="footer">'+md(e.footer.text)+'</div>':'')+'</div>';
}
policy.addEventListener('change',render);render();
if(new URLSearchParams(location.search).has('selftest')){let count=0;for(let i=0;i<cases.length;i++){policy.value=String(i);policy.dispatchEvent(new Event('change'));const p=cases[i],rendered=[...document.querySelectorAll('#members .status')].map(x=>x.textContent);if(rendered.length!==6||rendered.filter(x=>x==='PASS').length!==p.counts.passes||rendered.filter(x=>x==='WARNING').length!==p.counts.warnings||rendered.filter(x=>x==='STRIKE').length!==p.counts.strikes||!document.querySelector('#report').innerText.includes('Weekly Report'))throw Error('Club example mismatch');if(p.flagged.some(n=>!document.querySelector('#flagged').innerText.includes(n)))throw Error('Flag mismatch');count++;}policy.value='1';render();document.body.dataset.clubTest='passed-'+count;}
</script>
</html>
"""

def main():
    data=json.loads((HERE/'club_demo_data.json').read_text(encoding='utf-8'))
    safe=json.dumps(data,ensure_ascii=True).replace('<','\\u003c')
    (HERE/'club-demo.html').write_text(TEMPLATE.replace('__DATA__',safe),encoding='utf-8',newline='\n')
    print('Created standalone club-demo.html.')

if __name__=='__main__':
    main()
