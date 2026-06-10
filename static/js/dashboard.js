'use strict';

const STATE = {
  sessionId: null, monitoring: false, privacyMode: false, darkMode: true,
  timerSeconds: 0, timerRef: null, pollRef: null, charts: {},
  attnHistory: { labels: [], data: [] }, violHistory: { labels: [], data: [] },
  typeData: {}, alertsList: [], maxHistoryLen: 20,
};

const socket = io({ transports: ['websocket', 'polling'] });
socket.on('connect', () => toast('Connected to ClassGuard server', 'low'));
socket.on('disconnect', () => toast('Connection lost — reconnecting…', 'medium'));
socket.on('session_started', d => { STATE.sessionId = d.session_id; STATE.monitoring = true; updateSessionUI(true); startTimer(); startPolling(); toast('Monitoring session started', 'low'); });
socket.on('session_stopped', () => { STATE.monitoring = false; updateSessionUI(false); stopTimer(); stopPolling(); toast('Session stopped', 'low'); });
socket.on('attention_update', d => { updateAttentionMetrics(d); updateSubScores(d); pushAttnHistory(d); });
socket.on('violation_detected', d => { pushViolHistory(d); updateViolTypeChart(d.type); });
socket.on('alert_triggered', d => { addAlertToUI(d); showToastAlert(d); if (document.getElementById('t-voice')?.checked) speakMessage(d.message); const b = document.getElementById('alert-badge'); if (b) b.textContent = parseInt(b.textContent||0)+1; });
socket.on('live_frame', d => { const img = document.getElementById('live-frame'); if (img && d.frame) img.src = 'data:image/jpeg;base64,'+d.frame; setEl('ov-attn', d.attention+'%'); setEl('ov-count', d.student_count); });

function initCharts() {
  const isDark = document.documentElement.getAttribute('data-theme') !== 'light';
  const mutedColor = isDark ? '#8892a4' : '#64748b';
  const gridColor  = isDark ? 'rgba(255,255,255,.04)' : 'rgba(0,0,0,.06)';
  Chart.defaults.color = mutedColor;
  Chart.defaults.borderColor = gridColor;
  Chart.defaults.font.family = "'DM Mono', monospace";
  Chart.defaults.font.size = 10;

  const ac = document.getElementById('attnChart');
  if (ac) STATE.charts.attn = new Chart(ac, {
    type: 'line',
    data: { labels: [], datasets: [{ label: 'Attention %', data: [], borderColor: '#3b82f6', backgroundColor: 'rgba(59,130,246,.08)', borderWidth: 2, fill: true, tension: 0.4, pointRadius: 0, pointHoverRadius: 4 }] },
    options: { responsive: true, maintainAspectRatio: false, animation: { duration: 400 }, plugins: { legend: { display: false }, tooltip: { mode: 'index', intersect: false } }, scales: { x: { grid: { display: false }, ticks: { maxRotation: 0, maxTicksLimit: 8 } }, y: { min: 0, max: 100, ticks: { callback: v => v+'%', stepSize: 25 }, grid: { color: gridColor } } } }
  });

  const vc = document.getElementById('violChart');
  if (vc) STATE.charts.viol = new Chart(vc, {
    type: 'bar',
    data: { labels: [], datasets: [{ label: 'Violations', data: [], backgroundColor: 'rgba(248,113,113,.65)', borderRadius: 4 }] },
    options: { responsive: true, maintainAspectRatio: false, animation: { duration: 300 }, plugins: { legend: { display: false } }, scales: { x: { grid: { display: false }, ticks: { maxRotation: 0, maxTicksLimit: 10 } }, y: { min: 0, ticks: { stepSize: 1 }, grid: { color: gridColor } } } }
  });

  const tc = document.getElementById('typeChart');
  if (tc) STATE.charts.type = new Chart(tc, {
    type: 'doughnut',
    data: { labels: [], datasets: [{ data: [], backgroundColor: ['#f87171','#fbbf24','#3b82f6','#4ade80','#a78bfa','#14b8a6'], borderWidth: 0 }] },
    options: { responsive: true, maintainAspectRatio: false, cutout: '62%', animation: { duration: 500 }, plugins: { legend: { display: false } } }
  });
}

function pushAttnHistory(d) {
  const t = new Date(d.timestamp).toLocaleTimeString('en-GB',{hour:'2-digit',minute:'2-digit',second:'2-digit'});
  STATE.attnHistory.labels.push(t); STATE.attnHistory.data.push(d.attention);
  if (STATE.attnHistory.labels.length > STATE.maxHistoryLen) { STATE.attnHistory.labels.shift(); STATE.attnHistory.data.shift(); }
  if (STATE.charts.attn) { STATE.charts.attn.data.labels = [...STATE.attnHistory.labels]; STATE.charts.attn.data.datasets[0].data = [...STATE.attnHistory.data]; STATE.charts.attn.update('none'); }
}

function pushViolHistory(d) {
  const t = new Date(d.timestamp).toLocaleTimeString('en-GB',{hour:'2-digit',minute:'2-digit'});
  const L = STATE.violHistory.labels, V = STATE.violHistory.data;
  if (L[L.length-1] === t) V[V.length-1]++; else { L.push(t); V.push(1); if (L.length > STATE.maxHistoryLen) { L.shift(); V.shift(); } }
  if (STATE.charts.viol) { STATE.charts.viol.data.labels = [...L]; STATE.charts.viol.data.datasets[0].data = [...V]; STATE.charts.viol.update('none'); }
}

function updateViolTypeChart(type) {
  STATE.typeData[type] = (STATE.typeData[type]||0)+1;
  const labels = Object.keys(STATE.typeData).map(k=>k.replace(/_/g,' ').replace(/\b\w/g,l=>l.toUpperCase()));
  const data   = Object.values(STATE.typeData);
  if (STATE.charts.type) { STATE.charts.type.data.labels = labels; STATE.charts.type.data.datasets[0].data = data; STATE.charts.type.update('none'); }
  buildDonutLegend(labels, data);
}

function buildDonutLegend(labels, data) {
  const el = document.getElementById('donut-legend'); if (!el) return;
  const colors = ['#f87171','#fbbf24','#3b82f6','#4ade80','#a78bfa','#14b8a6'];
  el.innerHTML = labels.map((l,i)=>`<div class="legend-item"><div class="legend-dot" style="background:${colors[i%colors.length]}"></div><span>${l} (${data[i]})</span></div>`).join('');
}

function updateAttentionMetrics(d) {
  setEl('m-attention', d.attention!==undefined ? d.attention+'%' : '—');
  setEl('m-students', d.student_count!==undefined ? d.student_count : '—');
  setEl('ov-attn', d.attention+'%'); setEl('ov-count', d.student_count);
  setEl('rt-attn', d.attention+'%'); setEl('rt-head', d.head_pose+'%'); setEl('rt-eye', d.eye_gaze+'%');
  setEl('rt-posture', d.posture+'%'); setEl('rt-students', d.student_count); setEl('rt-simulated', d.simulated?'Yes (no camera)':'No');
  const ring = document.getElementById('attn-ring');
  if (ring) { ring.style.strokeDashoffset = 113*(1-d.attention/100); ring.style.stroke = d.attention>=70?'#4ade80':d.attention>=50?'#fbbf24':'#f87171'; }
}

function updateSubScores(d) {
  animateBar('bar-head',d.head_pose,'pct-head'); animateBar('bar-eye',d.eye_gaze,'pct-eye'); animateBar('bar-posture',d.posture,'pct-posture');
}

function animateBar(bid,val,pid) {
  const b=document.getElementById(bid),p=document.getElementById(pid);
  if(b)b.style.width=Math.min(100,Math.max(0,val||0))+'%';
  if(p)p.textContent=(val||0).toFixed(0)+'%';
}

function startPolling() { STATE.pollRef = setInterval(pollStats,5000); }
function stopPolling()  { if(STATE.pollRef){clearInterval(STATE.pollRef);STATE.pollRef=null;} }

async function pollStats() {
  if (!STATE.sessionId) return;

  try {
    const d = await fetch('/api/dashboard/stats').then(r=>r.json());

    if (!d.session_active) return;

    setEl('m-violations', d.active_violations ?? '—');
    setEl('m-alerts', d.unread_alerts ?? '—');

    const b = document.getElementById('alert-badge');
    if (b) b.textContent = d.unread_alerts || '0';

    loadRecommendations();

    // Refresh violations every 5 seconds
    loadViolations();

  } catch (e) {
    console.error(e);
  }
}

async function loadStudents() {
  try {
    const data = await fetch('/api/students/leaderboard?days=7').then(r=>r.json());
    renderStudentList(data); renderStudentsTable(data);
  } catch(e){}
}

function renderStudentList(data) {
  const el=document.getElementById('student-list'); if(!el) return;
  if(!data.length){el.innerHTML='<div class="empty-state">No student data yet.</div>';return;}
  el.innerHTML=data.slice(0,8).map(row=>{
    const s=row.student, score=row.discipline_score;
    const pillClass=score>=75?'pill-green':score>=55?'pill-amber':'pill-red';
    const initials=s.name.split(' ').map(n=>n[0]).join('').slice(0,2).toUpperCase();
    return `<div class="student-row"><div class="student-mini-avatar">${initials}</div><div style="flex:1"><div class="student-name">${s.name}</div><div class="student-roll">${s.roll_number}</div></div><span class="score-pill ${pillClass}">${score.toFixed(0)}%</span><span class="viol-count">${row.violations}v</span></div>`;
  }).join('');
}

function renderStudentsTable(data) {
  const tbody=document.getElementById('students-tbody'); if(!tbody) return;
  if(!data.length){tbody.innerHTML='<tr><td colspan="7" class="empty-state">No data</td></tr>';return;}
  tbody.innerHTML=data.map((row,i)=>{
    const s=row.student, score=row.discipline_score;
    const pillClass=score>=75?'pill-green':score>=55?'pill-amber':'pill-red';
    const trendColor=score>=75?'var(--green)':score>=55?'var(--amber)':'var(--red)';
    const trend=score>=75?'↑ Good':score>=55?'→ Stable':'↓ Declining';
    return `<tr><td>${i+1}</td><td>${s.name}</td><td style="font-family:var(--mono)">${s.roll_number}</td><td>${row.avg_attention.toFixed(1)}%</td><td>${row.violations}</td><td><span class="score-pill ${pillClass}">${score.toFixed(0)}/100</span></td><td style="color:${trendColor}">${trend}</td></tr>`;
  }).join('');
}

async function loadRecommendations() {
  try {
    const recs = await fetch(`/api/recommendations${STATE.sessionId?'?session_id='+STATE.sessionId:''}`).then(r=>r.json());
    renderRecommendations(recs);
  } catch(e){}
}

function renderRecommendations(recs) {
  const el=document.getElementById('recs-list'); if(!el) return;
  if(!recs.length){el.innerHTML='<div class="empty-state">No recommendations available.</div>';return;}
  el.innerHTML=recs.map(rec=>`<div class="rec-card"><div class="rec-card-header"><span class="rec-icon">${rec.icon}</span><span class="rec-title">${rec.title}</span><span class="rec-priority rp-${rec.priority}">${rec.priority}</span></div><div class="rec-body">${rec.description}</div></div>`).join('');
}

async function loadAlerts() {
  try {
    const url='/api/alerts'+(STATE.sessionId?`?session_id=${STATE.sessionId}`:'');
    const alerts=await fetch(url).then(r=>r.json());
    STATE.alertsList=alerts; renderAlerts(alerts); renderFullAlerts(alerts);
    const b=document.getElementById('alert-badge'); if(b)b.textContent=alerts.filter(a=>!a.is_read).length;
  } catch(e){}
}

function addAlertToUI(d) { STATE.alertsList.unshift({priority:d.priority,message:d.message,timestamp:d.timestamp,is_read:false,student_name:d.student_name}); renderAlerts(STATE.alertsList); }

function renderAlerts(alerts) {
  const el=document.getElementById('alerts-list'); if(!el) return;
  if(!alerts.length){el.innerHTML='<div class="empty-state">No alerts yet.</div>';return;}
  el.innerHTML=alerts.slice(0,6).map(a=>{
    const dotClass=a.priority==='high'?'dot-high':a.priority==='medium'?'dot-medium':'dot-low';
    const time=a.timestamp?new Date(a.timestamp).toLocaleTimeString('en-GB',{hour:'2-digit',minute:'2-digit'}):'';
    return `<div class="alert-item ${a.is_read?'':'unread'}"><div class="alert-priority-dot ${dotClass}"></div><div class="alert-content"><div class="alert-name">${a.student_name||'System'}</div><div class="alert-desc">${a.message}</div></div><div class="alert-time">${time}</div></div>`;
  }).join('');
}

function renderFullAlerts(alerts) {
  const el=document.getElementById('full-alerts-list'); if(!el) return;
  if(!alerts.length){el.innerHTML='<div class="empty-state">No alerts.</div>';return;}
  el.innerHTML=alerts.map(a=>{
    const dotClass=a.priority==='high'?'dot-high':a.priority==='medium'?'dot-medium':'dot-low';
    const time=a.timestamp?new Date(a.timestamp).toLocaleTimeString('en-GB',{hour:'2-digit',minute:'2-digit',second:'2-digit'}):'';
    const pill=`<span class="score-pill ${a.priority==='high'?'pill-red':a.priority==='medium'?'pill-amber':'pill-green'}">${a.priority}</span>`;
    return `<div class="alert-item"><div class="alert-priority-dot ${dotClass}"></div><div class="alert-content"><div class="alert-name">${a.student_name||'System'} ${pill}</div><div class="alert-desc">${a.message}</div></div><div class="alert-time">${time}</div></div>`;
  }).join('');
}

async function toggleMonitoring() {
  if (!STATE.monitoring) {
    const classId=document.getElementById('session-class-select')?.value;
    try {
      const r=await fetch('/api/sessions/start',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({class_id:classId?parseInt(classId):null,privacy_mode:STATE.privacyMode,student_count:0})});
      const d=await r.json();
      if(r.ok){STATE.sessionId=d.session_id;STATE.monitoring=true;updateSessionUI(true);startTimer();startPolling();loadStudents();loadRecommendations();}
      else toast('Failed to start: '+(d.error||'Error'),'high');
    } catch(e){toast('Server error','high');}
  } else {
    try {
      const r=await fetch('/api/sessions/stop',{method:'POST'});
      if(r.ok){STATE.monitoring=false;updateSessionUI(false);stopTimer();stopPolling();toast('Session stopped','low');}
    } catch(e){toast('Error stopping session','high');}
  }
}

function updateSessionUI(active) {
  const btn=document.getElementById('monitor-btn'), dot=document.getElementById('status-dot');
  const title=document.getElementById('status-title'), sub=document.getElementById('status-sub');
  const timerW=document.getElementById('timer-wrap');
  if(active){
    if(btn){btn.className='btn btn-danger';btn.innerHTML='<span class="btn-icon">■</span> Stop Monitoring';}
    if(dot)dot.classList.add('active');
    if(title)title.textContent='Session Active — Live Monitoring';
    if(sub)sub.textContent='AI detection running · MediaPipe + YOLOv8n';
    if(timerW)timerW.style.display='';
  } else {
    if(btn){btn.className='btn btn-primary';btn.innerHTML='<span class="btn-icon">▶</span> Start Monitoring';}
    if(dot)dot.classList.remove('active');
    if(title)title.textContent='Session Inactive';
    if(sub)sub.textContent='Click Start Monitoring to begin a new session';
    if(timerW)timerW.style.display='none';
    STATE.timerSeconds=0;
  }
}

function startTimer() {
  STATE.timerRef=setInterval(()=>{
    STATE.timerSeconds++;
    const h=Math.floor(STATE.timerSeconds/3600),m=Math.floor((STATE.timerSeconds%3600)/60),s=STATE.timerSeconds%60;
    setEl('session-timer',(h>0?String(h).padStart(2,'0')+':':'')+String(m).padStart(2,'0')+':'+String(s).padStart(2,'0'));
  },1000);
}
function stopTimer(){if(STATE.timerRef){clearInterval(STATE.timerRef);STATE.timerRef=null;}}

function showPage(name, el) {
  document.querySelectorAll('.page').forEach(p=>p.classList.remove('active'));
  document.querySelectorAll('.nav-link').forEach(l=>l.classList.remove('active'));
  const page=document.getElementById('page-'+name); if(page)page.classList.add('active');
  if(el)el.classList.add('active');
  const titles={dashboard:'Live Dashboard',live:'Live Camera Feed',alerts:'Alert Center',students:'Student Roster',classes:'Class Management',settings:'Settings'};
  setEl('page-title',titles[name]||name);
  if(name==='students')loadStudents();
  if(name==='alerts')loadAlerts();
  if(name==='classes')loadClasses();
}

async function loadClasses() {
  try {
    const classes=await fetch('/api/classes').then(r=>r.json());
    const tbody=document.getElementById('classes-tbody'); if(!tbody) return;
    tbody.innerHTML=classes.map(c=>`<tr><td>${c.name}</td><td>${c.room_number||'—'}</td><td>${c.schedule||'—'}</td><td>${c.faculty_name||'—'}</td><td>${c.student_count}</td><td><button class="btn btn-outline sm" onclick="startMonitorForClass(${c.id})">Monitor</button></td></tr>`).join('');
  } catch(e){}
}

function startMonitorForClass(classId){
  const sel=document.getElementById('session-class-select');if(sel)sel.value=classId;
  showPage('dashboard',document.querySelector('[data-page=dashboard]'));
}

async function markAllRead() {
  try{await fetch('/api/alerts/read_all',{method:'POST'});document.querySelectorAll('.alert-item.unread').forEach(el=>el.classList.remove('unread'));setEl('alert-badge','0');toast('All alerts marked as read','low');}catch(e){}
}

function toggleDarkMode() {
  STATE.darkMode=!STATE.darkMode;
  document.documentElement.setAttribute('data-theme',STATE.darkMode?'dark':'light');
}

function togglePrivacy() {
  STATE.privacyMode=!STATE.privacyMode;
  const btn=document.getElementById('privacy-toggle');if(btn)btn.style.color=STATE.privacyMode?'var(--amber)':'';
  const t=document.getElementById('t-blur');if(t)t.checked=STATE.privacyMode;
  toast(`Privacy mode ${STATE.privacyMode?'enabled — faces blurred':'disabled'}`,'low');
}

function triggerVoiceAlert(){
  const m=document.getElementById('voice-modal');if(m)m.style.display='flex';
  const sel=document.getElementById('voice-msg-select');
  if(sel)sel.onchange=function(){const c=document.getElementById('voice-custom');if(c)c.style.display=this.value==='custom'?'block':'none';};
}
function closeVoiceModal(){const m=document.getElementById('voice-modal');if(m)m.style.display='none';}
function sendVoiceAlert(){
  const sel=document.getElementById('voice-msg-select');if(!sel)return;
  const msg=sel.value==='custom'?(document.getElementById('voice-custom')?.value||''):(sel.value);
  if(msg)speakMessage(msg);closeVoiceModal();toast('Voice alert broadcast','low');
}
function speakMessage(text){
  if(!('speechSynthesis' in window)){alert('Voice alert: '+text);return;}
  window.speechSynthesis.cancel();const u=new SpeechSynthesisUtterance(text);u.rate=0.88;u.pitch=1.05;u.volume=1;
  const voices=window.speechSynthesis.getVoices();const pref=voices.find(v=>v.name.includes('Google')||v.name.includes('Samantha'));if(pref)u.voice=pref;
  window.speechSynthesis.speak(u);
}

async function buildHeatmap() {
  const container=document.getElementById('heatmap-root'); if(!container) return;
  let grid={};
  try{const r=await fetch('/api/dashboard/heatmap');if(r.ok)grid=await r.json();}catch(e){}
  if(!Object.keys(grid).length){
    ['Mon','Tue','Wed','Thu','Fri'].forEach(d=>['09','10','11','12','13','14','15','16'].forEach(h=>{grid[`${d}_${h}`]=Math.floor(Math.random()*9);}));
  }
  const days=['Mon','Tue','Wed','Thu','Fri'],hours=['09','10','11','12','13','14','15','16'];
  const maxV=Math.max(...Object.values(grid),1);
  let html=`<div class="heatmap-grid" style="grid-template-columns:38px repeat(${hours.length},1fr)"><div></div>`;
  hours.forEach(h=>{html+=`<div class="hm-col-label">${h}h</div>`;});
  days.forEach(day=>{
    html+=`<div class="hm-row-label">${day}</div>`;
    hours.forEach(h=>{
      const val=grid[`${day}_${h}`]||0, ratio=val/maxV;
      const alpha=(0.08+ratio*0.85).toFixed(2);
      const r=Math.round(59+ratio*(248-59)),g=Math.round(130+ratio*(113-130)),b=Math.round(246+ratio*(113-246));
      html+=`<div class="hm-cell" style="background:rgba(${r},${g},${b},${alpha})" data-tip="${val} violation${val!==1?'s':''} — ${day} ${h}:00"></div>`;
    });
  });
  html+='</div>';container.innerHTML=html;
}

function switchTab(group,tab,el){if(!el)return;el.closest('.tab-group').querySelectorAll('.tab').forEach(t=>t.classList.remove('active'));el.classList.add('active');}
function exportPDF(type){let url='/api/reports/weekly/pdf';if(type==='session'&&STATE.sessionId)url=`/api/reports/session/${STATE.sessionId}/pdf`;window.open(url,'_blank');}

function toast(message,level='low'){
  const container=document.getElementById('toast-container'); if(!container) return;
  const t=document.createElement('div');t.className=`toast ${level}`;
  const dotColor=level==='high'?'var(--red)':level==='medium'?'var(--amber)':'var(--green)';
  t.innerHTML=`<div class="toast-dot" style="background:${dotColor}"></div><span>${message}</span>`;
  container.appendChild(t);
  setTimeout(()=>{t.style.opacity='0';t.style.transform='translateY(10px)';t.style.transition='.3s';setTimeout(()=>t.remove(),300);},4000);
}
function showToastAlert(d){toast(`[${d.priority?.toUpperCase()}] ${d.message?.slice(0,80)}`,d.priority||'low');}
function setEl(id,val){const el=document.getElementById(id);if(el)el.textContent=val;}

document.addEventListener('DOMContentLoaded',()=>{
  initCharts();buildHeatmap();loadStudents();loadAlerts();loadRecommendations();loadViolations();
  fetch('/api/dashboard/stats').then(r=>r.json()).then(d=>{
    if(d.session_active){STATE.sessionId=d.session_id;STATE.monitoring=true;updateSessionUI(true);STATE.timerSeconds=d.duration_seconds||0;startTimer();startPolling();}
  }).catch(()=>{});
  if('speechSynthesis' in window)window.speechSynthesis.getVoices();
});

// ── Camera config state ───────────────────────────────────────
const CAMERA_CONFIG = { type: 'local', url: '', index: 0 };

function setCamType(type, el) {
  CAMERA_CONFIG.type = type;
  document.querySelectorAll('.cam-type-btn').forEach(b => b.classList.remove('active'));
  if (el) el.classList.add('active');
  ['local','ip','rtsp','sim'].forEach(t => {
    const s = document.getElementById('cam-'+t);
    if (s) s.style.display = t === type ? '' : 'none';
  });
  // Clear test result when switching type
  const r = document.getElementById('cam-test-result');
  if (r) r.innerHTML = '';
}

function getCamUrl() {
  const type = document.querySelector('.cam-type-btn.active')?.dataset.type || 'local';
  if (type === 'ip')   return (document.getElementById('cam-ip-url')?.value   || '').trim();
  if (type === 'rtsp') return (document.getElementById('cam-rtsp-url')?.value || '').trim();
  return '';
}

function saveCameraConfig() {
  CAMERA_CONFIG.type  = document.querySelector('.cam-type-btn.active')?.dataset.type || 'ip';
  CAMERA_CONFIG.index = parseInt(document.getElementById('cam-index')?.value || '0');

  // Build the final URL
  if (CAMERA_CONFIG.type === 'ip') {
    let raw = (document.getElementById('cam-ip-url')?.value || '').trim().replace(/\/$/, '');
    if (!raw.startsWith('http')) raw = 'http://' + raw;
    // Store the base URL — monitor will append /video automatically
    CAMERA_CONFIG.url = raw;
  } else if (CAMERA_CONFIG.type === 'rtsp') {
    CAMERA_CONFIG.url = (document.getElementById('cam-rtsp-url')?.value || '').trim();
  } else {
    CAMERA_CONFIG.url = '';
  }

  const label = CAMERA_CONFIG.type === 'ip'   ? `📱 IP Webcam: ${CAMERA_CONFIG.url}` :
                CAMERA_CONFIG.type === 'rtsp'  ? `📷 RTSP: ${CAMERA_CONFIG.url}` :
                CAMERA_CONFIG.type === 'sim'   ? '🤖 Simulation mode' :
                `💻 Webcam #${CAMERA_CONFIG.index}`;

  // Update status banner
  const sub = document.getElementById('status-sub');
  if (sub && !STATE.monitoring) sub.textContent = `${label} — click Start Monitoring`;

  toast(`✅ Camera saved: ${label}`, 'low');
  showPage('dashboard', document.querySelector('[data-page=dashboard]'));
}

async function testCamera() {
  const type  = document.querySelector('.cam-type-btn.active')?.dataset.type || 'local';
  const url   = getCamUrl();
  const index = parseInt(document.getElementById('cam-index')?.value || '0');
  const resultEl = document.getElementById('cam-test-result');

  // Validate URL for IP/RTSP before even sending
  if (type === 'ip' && !url) {
    if (resultEl) resultEl.innerHTML = renderResult(false, 'Enter the IP Webcam URL first (e.g. http://192.168.1.10:8080)');
    return;
  }
  if (type === 'rtsp' && !url) {
    if (resultEl) resultEl.innerHTML = renderResult(false, 'Enter the RTSP URL first');
    return;
  }

  if (resultEl) resultEl.innerHTML = `
    <div style="display:flex;align-items:center;gap:8px;color:var(--amber);font-size:12px">
      <div class="spinner"></div>
      <span id="test-msg">Checking network reachability…</span>
    </div>`;

  // Show step-by-step progress for IP cameras
  if (type === 'ip') {
    updateTestMsg('Step 1/3: Checking HTTP connection to ' + url + ' …');
  }

  try {
    const r = await fetch('/api/camera/test', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ type, url, index })
    });
    const d = await r.json();

    if (resultEl) {
      resultEl.innerHTML = d.ok
        ? renderResult(true,  d.message, d.stream_url)
        : renderResult(false, d.message, '', type);
    }

    if (d.ok) {
      // Auto-save on success
      CAMERA_CONFIG.type  = type;
      CAMERA_CONFIG.url   = d.stream_url || url;
      CAMERA_CONFIG.index = index;
      toast('Camera test passed — config saved', 'low');
    }
  } catch(e) {
    if (resultEl) resultEl.innerHTML = renderResult(false,
      'Could not reach the ClassGuard server itself. Is Python app.py running?');
  }
}

function updateTestMsg(msg) {
  const el = document.getElementById('test-msg');
  if (el) el.textContent = msg;
}

function renderResult(ok, message, streamUrl='', type='') {
  const icon  = ok ? '✅' : '❌';
  const color = ok ? 'var(--green)' : 'var(--red)';
  let html = `<div style="background:${ok?'rgba(74,222,128,.08)':'rgba(248,113,113,.08)'};border:1px solid ${ok?'rgba(74,222,128,.2)':'rgba(248,113,113,.2)'};border-radius:10px;padding:14px 16px;margin-top:4px">
    <div style="font-size:13px;font-weight:600;color:${color};margin-bottom:6px">${icon} ${ok?'Connection successful':'Connection failed'}</div>
    <div style="font-size:12px;color:var(--text-muted);line-height:1.6">${message}</div>`;

  if (ok && streamUrl) {
    html += `<div style="font-size:11px;color:var(--text-faint);margin-top:8px;font-family:var(--mono)">Stream: ${streamUrl}</div>`;
  }

  if (!ok) {
    // Add checklist specific to type
    const checks = type === 'ip' ? [
      'Open the <strong>IP Webcam</strong> app on your phone',
      'Tap <strong>"Start server"</strong> at the bottom of the app',
      'Check the URL shown on the phone screen matches what you entered',
      'Make sure phone and computer are on the <strong>same Wi-Fi network</strong>',
      'Try disabling your computer firewall temporarily',
      'Enter just the base URL like <code style="background:var(--surface3);padding:1px 4px;border-radius:3px">http://192.168.1.10:8080</code>',
    ] : type === 'rtsp' ? [
      'Verify the camera is powered on and connected to the network',
      'Double-check username and password in the URL',
      'Confirm the port (default 554) and stream path',
      'Try pinging the camera IP from your PC first',
    ] : [
      'Check that no other app is using the webcam',
      'Try a different webcam index (0, 1, or 2)',
      'Ensure OpenCV is installed: pip install opencv-python',
    ];
    html += `<div style="margin-top:10px"><div style="font-size:11px;font-weight:600;color:var(--text-muted);margin-bottom:6px">Troubleshooting checklist:</div><ol style="padding-left:18px;font-size:11px;color:var(--text-muted);line-height:2">${checks.map(c=>`<li>${c}</li>`).join('')}</ol></div>`;
  }

  html += '</div>';
  return html;
}

// Live URL preview as user types
document.addEventListener('DOMContentLoaded', () => {
  const ipInput = document.getElementById('cam-ip-url');
  if (ipInput) {
    ipInput.addEventListener('input', () => {
      const preview = document.getElementById('ip-stream-preview');
      let url = ipInput.value.trim().replace(/\/$/, '');
      if (!url.startsWith('http') && url) url = 'http://' + url;
      if (preview) preview.textContent = url ? (url + '/video') : 'http://192.168.1.10:8080/video';
      // Clear old result
      const r = document.getElementById('cam-test-result'); if (r) r.innerHTML = '';
    });
  }

  // Add spinner CSS dynamically
  const style = document.createElement('style');
  style.textContent = `.spinner{width:14px;height:14px;border:2px solid rgba(251,191,36,.3);border-top-color:var(--amber);border-radius:50%;animation:spin .7s linear infinite;flex-shrink:0}@keyframes spin{to{transform:rotate(360deg)}}`;
  document.head.appendChild(style);
});

// ── Override toggleMonitoring to include camera config ────────
// (replaces the previous version)
window.toggleMonitoring = async function() {
  if (!STATE.monitoring) {
    const classId = document.getElementById('session-class-select')?.value;
    try {
      const r = await fetch('/api/sessions/start', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          class_id:     classId ? parseInt(classId) : null,
          privacy_mode: STATE.privacyMode,
          student_count: 0,
          camera_type:  CAMERA_CONFIG.type,
          camera_url:   CAMERA_CONFIG.url,
          camera_index: CAMERA_CONFIG.index,
        })
      });
      const d = await r.json();
      if (r.ok) {
        STATE.sessionId = d.session_id;
        STATE.monitoring = true;
        updateSessionUI(true);
        startTimer();
        startPolling();
        loadStudents();
        loadRecommendations();
        toast(`Monitoring started (${d.camera_type || 'local'})`, 'low');
      } else {
        toast('Failed to start: ' + (d.error || 'Error'), 'high');
      }
    } catch(e) { toast('Server connection error', 'high'); }
  } else {
    try {
      const r = await fetch('/api/sessions/stop', { method: 'POST' });
      if (r.ok) {
        STATE.monitoring = false;
        updateSessionUI(false);
        stopTimer();
        stopPolling();
        toast('Session stopped. Report available in Reports.', 'low');
      }
    } catch(e) { toast('Error stopping session', 'high'); }
  }
};

// ── Face enrollment ───────────────────────────────────────────
async function loadEnrollmentGrid() {
  const grid = document.getElementById('enrollment-grid');
  if (!grid) return;
  grid.innerHTML = '<div class="empty-state">Loading students…</div>';
  try {
    const students = await fetch('/api/students').then(r => r.json());
    if (!students.length) { grid.innerHTML = '<div class="empty-state">No students found. Add students first.</div>'; return; }
    grid.innerHTML = students.map(s => {
      const initials = s.name.split(' ').map(n=>n[0]).join('').slice(0,2).toUpperCase();
      const enrolled = s.has_face;
      return `
        <div class="student-enroll-card" id="enroll-card-${s.id}">
          <div class="enroll-card-header">
            <div class="enroll-avatar">${initials}</div>
            <div>
              <div class="enroll-name">${s.name}</div>
              <div class="enroll-roll">${s.roll_number}</div>
            </div>
          </div>
          <div class="enroll-face-area">
            ${s.face_image_path
              ? `<img src="${s.face_image_path}" class="enroll-photo" alt="Face" id="photo-${s.id}" onerror="this.style.display='none'">`
              : `<div class="enroll-photo" style="display:flex;align-items:center;justify-content:center;color:var(--text-faint);font-size:11px" id="photo-${s.id}">No photo enrolled</div>`}
            <div class="enroll-status ${enrolled?'enrolled':'not-enrolled'}" id="status-${s.id}">
              ${enrolled ? '✅ Face enrolled — AI can identify this student' : '⬜ Not enrolled — AI will not recognize this student'}
            </div>
            <div class="enroll-actions">
              <label class="btn btn-outline sm file-upload-wrap" style="flex:1;justify-content:center">
                📷 Upload photo
                <input type="file" accept="image/*" onchange="uploadFace(${s.id}, this)">
              </label>
              ${enrolled ? `<button class="btn btn-outline sm" onclick="deleteFace(${s.id})" style="color:var(--red)">✕</button>` : ''}
            </div>
          </div>
        </div>`;
    }).join('');
  } catch(e) { grid.innerHTML = '<div class="empty-state">Error loading students.</div>'; }
}

async function uploadFace(studentId, input) {
  if (!input.files[0]) return;
  const statusEl = document.getElementById(`status-${studentId}`);
  if (statusEl) statusEl.textContent = '⏳ Processing face encoding…';

  const form = new FormData();
  form.append('photo', input.files[0]);

  try {
    const r = await fetch(`/api/students/${studentId}/enroll_face`, { method: 'POST', body: form });
    const d = await r.json();
    if (r.ok) {
      toast(`✅ Face enrolled: ${d.message}`, 'low');
      loadEnrollmentGrid();   // refresh
    } else {
      toast(`❌ Enrollment failed: ${d.error}`, 'high');
      if (statusEl) statusEl.textContent = `❌ ${d.error}`;
    }
  } catch(e) {
    toast('Network error during enrollment', 'high');
  }
}

async function deleteFace(studentId) {
  if (!confirm('Remove face enrollment for this student?')) return;
  try {
    await fetch(`/api/students/${studentId}/enroll_face`, { method: 'DELETE' });
    toast('Face enrollment removed', 'low');
    loadEnrollmentGrid();
  } catch(e) { toast('Error removing face', 'high'); }
}

// Extend showPage to handle new pages
const _origShowPage = window.showPage;
window.showPage = function(name, el) {
  _origShowPage(name, el);
  if (name === 'faces')  loadEnrollmentGrid();
  if (name === 'camera') { /* already rendered */ }
};

// Add titles for new pages
const extraTitles = { faces: 'Face Enrollment', camera: 'Camera Setup' };
const _origTitles = { dashboard:'Live Dashboard',live:'Live Camera Feed',alerts:'Alert Center',students:'Student Roster',classes:'Class Management',settings:'Settings' };
Object.assign(_origTitles, extraTitles);


// ── IP Quick-fill & auto-start helpers ───────────────────────
function prefillIP(url) {
  const input = document.getElementById('cam-ip-url');
  if (input) {
    input.value = url;
    input.dispatchEvent(new Event('input'));  // trigger preview update
    input.style.borderColor = 'rgba(59,130,246,.8)';
  }
  // Also make sure IP type is selected
  const btn = document.querySelector('.cam-type-btn[data-type="ip"]');
  if (btn) setCamType('ip', btn);
}

// Auto-configure: when user opens the camera page, pre-select IP Webcam 
// and fill the known IP so they just need to click Save
function autoConfigureKnownIP() {
  const ipBtn = document.querySelector('.cam-type-btn[data-type="ip"]');
  if (ipBtn) setCamType('ip', ipBtn);
  const input = document.getElementById('cam-ip-url');
  if (input && !input.value) {
    input.value = 'http://100.103.93.179:8080';
    input.dispatchEvent(new Event('input'));
  }
}

// One-click connect: set config and immediately start monitoring
async function connectAndStart(url) {
  CAMERA_CONFIG.type = 'ip';
  CAMERA_CONFIG.url  = url.rstrip ? url : url.trim().replace(/\/$/, '');
  CAMERA_CONFIG.index = 0;
  
  // Switch to dashboard
  showPage('dashboard', document.querySelector('[data-page=dashboard]'));
  
  // Auto-select this class and start
  toast('Connecting to ' + url + ' …', 'low');
  await new Promise(r => setTimeout(r, 500));
  
  if (!STATE.monitoring) {
    window.toggleMonitoring();
  }
}
async function loadViolations() {
    try {
        const violations = await fetch('/api/violations')
            .then(r => r.json());

         renderViolations(
        data.sort((a,b)=>b.id-a.id).slice(0,10) );
    } catch (e) {
        console.error(e);
    }
}
function renderViolations(data) {

    const container = document.getElementById('violations-list');

    if (!container) {
        console.log("violations-list not found");
        return;
    }

    console.log("Rendering violations:", data);

    let html = "";

    data.forEach(v => {

        html += `
       <div style="
       border:1px solid rgba(255,255,255,.08);
       padding:15px;
       margin:10px;
       border-radius:12px;
       background:#1b2440;
       display:inline-block;
       width:320px;
       vertical-align:top;
       ">

            <h3>${v.violation_type}</h3>

            <p><b>Student:</b> ${v.student_name || 'Unknown'}</p>

            <p><b>Confidence:</b> ${v.confidence}</p>

            <p><b>Time:</b> ${v.timestamp}</p>

            ${v.evidence_image_path ?
    `<img
        src="${v.evidence_image_path}"
        style="
            width:100%;
            max-width:280px;
            border-radius:8px;
            margin-top:10px;
            cursor:pointer;
            display:block;
        "
        onclick="window.open('${v.evidence_image_path}','_blank')"
    >`
    : '<p>No image</p>'
}

        </div>
        `;
    });

    container.innerHTML = html;
container.style.display = "flex";
container.style.flexWrap = "wrap";
container.style.gap = "15px";
}