'use strict';
/* Defilade 한글패치 런처 화면 동작. Python 쪽(launcher.py Api)은 window.pywebview.api 로 부른다. */
const $ = s => document.querySelector(s);
const $$ = s => [...document.querySelectorAll(s)];
const S = { info: null, st: null, busy: false, job: null, since: 0, asked: false };

/* ---------- 창 크기에 맞춰 1536×976 화면을 비율대로 축소 */
function fit() {
  const st = $('#stage'), w = innerWidth, h = innerHeight;
  const s = Math.min(w / 1536, h / 976);
  st.style.transform = `translate(${(w - 1536 * s) / 2}px,${(h - 976 * s) / 2}px) scale(${s})`;
}
addEventListener('resize', fit); fit();

/* ---------- 공통 */
const ICON = {
  ok: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="11" fill="#5cc85a"/><path d="m7 12.5 3.2 3.2L17.5 8.5" fill="none" stroke="#0f1a10" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  warn: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="11" fill="#e8c25a"/><path d="M12 6.5v7M12 16.8v.4" stroke="#1d1706" stroke-width="2.6" stroke-linecap="round"/></svg>',
  bad: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="11" fill="#ef7d6b"/><path d="m8 8 8 8M16 8l-8 8" stroke="#240c08" stroke-width="2.6" stroke-linecap="round"/></svg>',
  off: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="10" fill="none" stroke="#cfd4cd" stroke-width="2"/><path d="M8 12h8" stroke="#cfd4cd" stroke-width="2.4" stroke-linecap="round"/></svg>',
  spin: '<span class="spin"></span>',
};
const esc = t => String(t ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

function foot(msg, kind = 'ok') {
  $('#footMsg').textContent = msg; $('#footMsg').title = msg;
  $('#fDot').className = 'dot' + (kind === 'busy' ? ' busy' : kind === 'bad' ? ' bad' : '');
}
function modal(title, text, buttons) {
  return new Promise(res => {
    $('#mT').textContent = title; $('#mP').textContent = text;
    const box = $('#mB'); box.innerHTML = '';
    buttons.forEach(([label, val, pri]) => {
      const b = document.createElement('button');
      b.className = 'btn' + (pri ? ' pri' : ''); b.textContent = label;
      b.onclick = () => { $('#modal').classList.remove('show'); res(val); };
      box.appendChild(b);
    });
    $('#modal').classList.add('show');
  });
}
const alertBox = (t, m) => modal(t, m, [['확인', true, true]]);
const confirmBox = (t, m, yes = '진행', no = '취소') => modal(t, m, [[no, false], [yes, true, true]]);

/* [뺌] 제보하기 창 */

/* ---------- 메뉴 */
function go(page) {
  $$('.nav').forEach(n => n.classList.toggle('on', n.dataset.page === page));
  $$('.page').forEach(p => p.classList.toggle('show', p.id === 'pg-' + page));
  $('#home').style.display = page === 'home' ? '' : 'none';
}
$$('.nav').forEach(n => n.onclick = () => go(n.dataset.page));
$$('[data-go]').forEach(b => b.onclick = () => go(b.dataset.go));
$$('[data-link]').forEach(b => b.onclick = () => api().open_link(b.dataset.link));
$('#fHelp').onclick = () => { go('about'); $('#helpBox').scrollIntoView({ behavior: 'smooth' }); };

/* ---------- 정보·공지 */
function fillInfo(info) {
  $('#kvVer').textContent = info.version;   // "정식" 글자 뺌
  $('#kvGame').textContent = info.game_version;
  $('#pShaOrig').textContent = info.original_sha256;
  $('#pShaKo').textContent = info.patched_sha256;
  $('#pGameTitle').textContent = info.game_title + ' · 한국어 패치 ' + info.version + ' · 지원 게임 ' + info.game_build;
  $('#aGame').textContent = info.game_title; $('#aVer').textContent = info.version; $('#aDate').textContent = info.release_date;
  $('#sBackupName').textContent = info.backup_dir;
  $('#nlist').innerHTML = info.notes.slice(0, 4).map((n, i) =>
    `<button class="nrow" data-n="${i}"><span class="dt">${esc(n.date)}</span><span class="tt">${esc(n.title)}</span></button>`).join('');
  $('#notesList').innerHTML = info.notes.map((n, i) =>
    `<div class="box note" id="note-${i}"><div class="meta"><span class="dt">${esc(n.date)}</span><span class="vv">${esc(n.version)}</span><b>${esc(n.title)}</b></div>
     <ul>${n.items.map(t => `<li>${esc(t)}</li>`).join('')}</ul></div>`).join('');
  $$('.nrow').forEach(r => r.onclick = () => {
    go('notes');
    const el = $('#note-' + r.dataset.n);
    $$('.note').forEach(x => x.classList.remove('hl')); el.classList.add('hl');
    el.scrollIntoView({ behavior: 'smooth', block: 'center' });
  });
}

/* ---------- 상태 */
const BLOCKED = ['not_installed', 'missing_folder', 'not_genuine', 'error'];
const usable = () => S.st && !BLOCKED.includes(S.st.state);
function setLine(cls, icon, text) {
  const line = $('#stLine');
  line.className = 'st ' + cls; line.innerHTML = ICON[icon] + `<span>${esc(text)}</span>`; line.title = text;
}

// (v1.3) 게임 파일 고친 부분은 이 판과 같고 한국어 표만 이전 판(설치 기록의 판 번호가 다름) → 업데이트 가능
function olderKr(st) {
  return !!(st && st.state === 'patched' && (!st.kr_files || st.net_addable) && st.installed && st.installed.version && st.installed.version !== S.info.version);
}
// (v1.5) 업데이트 안전망: 꺼짐(Steam 검사 등) / pck 만 원본으로 돌아감 / 게임 업데이트 뒤 일부만 한국어
const netOff = st => !!(st && st.state === 'patched' && st.kr_files && st.net_addable && !olderKr(st));
const netNone = st => !!(st && st.state === 'patched' && st.kr_files && st.net && !['on', 'na'].includes(st.net) && !st.net_addable);   // (v1.5.13) 안전망을 넣을 수 없는 설치: 언어를 직접 고름
const netTell = st => !!(st && st.net_tell);   // (v1.5.16) 사용자가 할 일이 있는 안전망 상태: 까닭(net_text)을 「한글패치」 화면에 그대로 보여 줌
const runBad = st => !!(st && st.net_run && st.net_run.alert);   // (v1.5.16) 직전 실행에서 스크립트 일부만 바뀜: 정상으로 보이지 않게
const seOff = st => netOff(st) && st.net === 'se_off';   // (v1.5.16) DefiladeSE 를 나중에 깔았음: 다시 설치하면 함께 쓰도록 맞춰짐
const netOnly = st => !!(st && st.state === 'original' && st.net === 'on');
const netUpd = st => !!(st && st.state === 'unknown' && st.note && st.net === 'on' && !/옛 빌드/.test(st.note) && !st.can_net_only);
// (v1.5.6) 지원 목록보다 새 게임 빌드: 「안전망만 설치」(pck 는 건드리지 않음) / 이미 안전망 설치됨
const netNew = st => !!(st && st.state === 'unknown' && st.can_net_only && !st.can_install);
const netNewOn = st => netNew(st) && !!st.net_only_installed;

/* ---------- 준비·상태 확인 오류 (v1.5.11): 상태 칸에 이유를 보여 주고 [다시 확인]·[오류 내용 복사]를 띄운다 */
const problem = () => S.fail || (!S.busy && S.st && S.st.problem) || null;
function paintProblem() {
  const p = problem();
  $('#card').classList.toggle('err', !!p);
  if (!p) return;
  setLine('bad', 'bad', p.text);
  $('#pState').textContent = p.text;
  $('#kvInst').textContent = '확인 못 함';
  if (S.fail) {   // 준비가 안 된 동안에는 설치를 시작하지 않는다(되돌리기는 그대로)
    $('#btnInstall').disabled = $('#pInstall').disabled = true;
    $('#installSub').textContent = '런처 준비 오류를 먼저 확인해 주세요';
  }
  if (!S.busy) foot(p.title + ' · 홈 화면의 상태 칸을 확인해 주세요', 'bad');
}
function screenProblem(title, text, e) {   // 런처 쪽 답을 못 받았거나 화면에서 난 오류
  const detail = e ? (e.name || 'Error') + ': ' + (e.message || e) : '응답 없음';
  try { const r = api().screen_error(title + ' · ' + detail + (e && e.stack ? '\n' + e.stack : '')); if (r && r.catch) r.catch(() => {}); } catch (_) {}
  return { ok: false, title, text, copy: '[Defilade 한글패치 런처' + (S.info ? ' ' + S.info.version : '') + '] 화면 오류\n이유: ' + text + '\n내용: ' + detail };
}
async function checkReady() {
  if (!api().prepare) { S.fail = null; return; }
  try {
    const r = await api().prepare();
    S.fail = r && r.ok === false ? r : null;
  } catch (e) { S.fail = screenProblem('런처 준비를 확인하지 못했습니다', '런처 준비를 확인하지 못했습니다. 런처를 닫고 다시 실행해 주세요.', e); }
}
async function recheck() {
  if (S.busy || S.checking) return;
  S.checking = true; $('#errRetry').disabled = true;
  try {
    if (!S.info) await start();
    else { await checkReady(); await refresh(false); }
  } finally { S.checking = false; $('#errRetry').disabled = false; }
}
async function copyProblem() {
  const p = problem(); if (!p) return;
  let ok = false;
  try { await navigator.clipboard.writeText(p.copy); ok = true; } catch (_) {
    const t = document.createElement('textarea'); t.value = p.copy; document.body.appendChild(t); t.select();
    try { ok = document.execCommand('copy'); } catch (_) {} t.remove();
  }
  const b = $('#errCopy'); b.textContent = ok ? '복사했습니다' : '복사하지 못함';
  setTimeout(() => { b.textContent = '오류 내용 복사'; }, 2000);
}
$('#errRetry').onclick = recheck;
$('#errCopy').onclick = copyProblem;

function showStatus() { paintStatus(); paintProblem(); }
function paintStatus() {
  const st = S.st || {};
  const labels = {
    patched: ['ok', '한글패치가 설치되어 있습니다.'],
    original: ['off', '확인된 게임 원본입니다.'],
    other_patch: ['warn', '이전 버전 한글패치가 적용되어 있습니다.'],
    missing: ['bad', '게임 파일(Defilade.exe·Defilade.pck)이 없습니다. Steam 무결성 검사가 필요합니다.'],
    unknown: ['warn', '지원하지 않는 게임 버전입니다. 게임이 업데이트되었을 수 있습니다.'],
    not_installed: ['bad', st.message || 'Steam 설치 기록을 찾지 못했습니다.'],
    missing_folder: ['bad', st.message || 'Steam 설치 기록에 적힌 게임 폴더가 없습니다.'],
    not_genuine: ['bad', st.short || st.reason || 'Steam 설치 확인에 실패했습니다.'],
    error: ['bad', st.message || '파일을 읽지 못했습니다.'],
  };
  if (!S.st) setLine('off', 'spin', '설치 상태를 확인하는 중…');
  else {
    let [kind, message] = labels[st.state] || ['bad', '게임 상태를 확인하지 못했습니다.'];
    // 설치 기록의 판 번호가 이 런처와 같으면 최신
    if (st.state === 'other_patch' && st.installed && st.installed.version === S.info.version) [kind, message] = ['ok', '최신 한글패치가 적용되어 있습니다.'];
    if (olderKr(st)) [kind, message] = ['warn', st.installed.version + ' 설치됨 · ' + S.info.version + ' 업데이트 가능'];
    if (netOff(st)) [kind, message] = ['warn', '업데이트 안전망이 꺼져 있습니다 · 다시 설치하면 켜짐'];
    if (seOff(st)) [kind, message] = ['warn', 'DefiladeSE가 있습니다 · 다시 설치하면 함께 쓸 수 있음'];
    if (netOnly(st)) [kind, message] = ['warn', st.se ? '게임 파일이 원본으로 돌아갔습니다 · 다시 설치 필요' : '게임 파일이 원본으로 돌아가 일부만 한국어입니다'];
    if (netUpd(st)) [kind, message] = ['warn', '게임이 업데이트되어 일부만 한국어입니다'];
    if (netNew(st)) [kind, message] = netNewOn(st) ? ['warn', '안전망 설치됨(새 게임 버전)'] : ['warn', '새 게임 버전입니다 · 안전망만 설치할 수 있습니다'];
    setLine(kind === 'ok' ? '' : kind, kind === 'off' ? 'off' : kind, message);
  }
  $('#kvGame').textContent = S.st ? ((st.game_version || '') + (st.steam_build ? (st.game_version ? ' · ' : '') + '빌드 ' + st.steam_build : '') || '-') : S.info.game_version;   // 게임 빌드는 패치 여부와 상관없이 항상 표시
  /* 설치 기록(receipt.json)의 "설치된 패치 · 설치 시각" — 위 "패치 버전·릴리즈 날짜"는 이 런처 자신의 값. 기록이 없거나 깨졌거나 되돌린 뒤면 줄을 숨김 */
  const inst = S.st && st.installed && st.installed.version && st.installed.at ? st.installed : null;
  // "설치 상태" 한 줄: "v1.9 설치됨 · 01-02 16:10" / 기록 없으면 상태로 짧게
  const shortAt = (t) => { const m = String(t).match(/(\d{2})-(\d{2})[ T](\d{2}:\d{2})/); return m ? m[1] + '-' + m[2] + ' ' + m[3] : String(t); };
  $('#kvInst').textContent = !S.st ? '확인 중…' : inst ? inst.version + ' · ' + shortAt(inst.at) : netNewOn(st) ? '안전망만 설치됨' : netOnly(st) || netUpd(st) ? '일부만 한국어(안전망)' : st.state === 'patched' ? '설치됨' : st.state === 'other_patch' ? '이전 버전 설치됨' : '설치 안 됨';
  $('#pVersion').textContent = !S.st ? '확인 중…' : (st.game_version || '-') + (st.steam_build ? ' · Steam 빌드 ' + st.steam_build : '') + (st.state === 'unknown' && st.steam_build ? '  (지원 빌드: ' + (S.info.supported_builds || [S.info.steam_build]).join(', ') + ')' : '');
  $('#pShaNow').textContent = st.sha256 || '-';
  $('#pState').textContent = st.state === 'not_genuine' ? (st.reason || '-') : st.state === 'unknown' && st.note ? st.note : netTell(st) ? st.net_text : runBad(st) ? st.net_run.text : labels[st.state]?.[1] || (S.st ? '-' : '확인 중…');
  $('#pVerify').disabled = S.busy || !S.st || st.state === 'not_genuine' || BLOCKED.includes(st.state);
  $('#pPath').textContent = st.path || '-';
  $('#sPath').textContent = st.path || '찾지 못함';
  $('#pGenuine').textContent = !S.st ? '확인 중…' : st.state === 'not_genuine' ? st.reason : st.path && st.state !== 'error' ? '확인됨' : '-';
  $('#pBackup').textContent = !S.st || st.state === 'not_genuine' ? '-' : st.backup ? '검증된 원본 백업 있음' : ['patched', 'other_patch'].includes(st.state) ? '이 런처의 원본 백업 없음 · 설정에서 원본 백업 등록 또는 Steam 무결성 검사' : '아직 없음 (설치할 때 자동으로 만듭니다)';
  $('#sImport').disabled = S.busy || !st.can_import;
  $('#pFiles').innerHTML = (st.files || []).map(f => '<div class="fileRow"><span>' + esc(f.path) + '</span><span>' + esc(f.text || f.state) + '</span></div>').join('') || '확인할 파일 정보가 없습니다.';
  $('#pRestore').disabled = S.busy || !st.can_restore;
  const reinst = reinstallable(st);   // (v1.5.5) 이 판이 이미 설치됨: 잠그지 않고 「다시 설치하기」
  const nnew = netNew(st);   // (v1.5.6) 새 게임 빌드: 안전망만 설치
  $('#pInstall').disabled = S.busy || !(st.can_install || reinst || nnew);
  $('#btnInstall').disabled = S.busy || !(st.can_install || reinst || nnew);
  $('#pInstall').textContent = nnew ? (netNewOn(st) ? '안전망 다시 설치' : '안전망만 설치') : reinst ? '다시 설치하기' : '패치 설치하기';
  $('#installTitle').textContent = nnew ? (netNewOn(st) ? '안전망 설치됨' : '안전망만 설치') : reinst ? '이미 설치됨' : '패치 설치하기';
  let sub = st.can_install ? '확인된 원본을 백업하고 한글패치를 적용합니다' : '상태를 확인하고 필요한 복원 절차를 진행해 주세요';
  if (!S.st) sub = '상태 확인 중…';
  else if (st.state === 'not_genuine') sub = st.short || 'Steam 확인이 필요합니다';
  else if (st.state === 'unknown' && st.note) sub = '지원하지 않는 게임 빌드' + (st.steam_build ? '(' + st.steam_build + ')' : '') + '입니다';
  else if (st.state === 'unknown') sub = '원본이 아닌 파일입니다 (Steam 무결성 검사 필요)';
  else if (st.state === 'missing') sub = '게임 파일이 없습니다';
  if (st.state === 'patched') sub = st.kr_files ? netNone(st) ? '설치됨 · 게임 옵션에서 한국어 고르기' : '설치됨 · 게임을 켜면 한국어로 나옴' : olderKr(st) ? '새 버전의 한국어 표로 업데이트합니다' : '한국어 파일을 다시 넣습니다';
  if (reinst) sub = '다시 설치하기 · 누르면 같은 판을 다시 설치합니다';
  if (st.state === 'other_patch' && st.backup) sub = '이전 버전을 되돌리고 새 버전을 설치합니다';
  if (netOff(st)) sub = '업데이트 안전망을 다시 켭니다';
  if (seOff(st)) sub = 'DefiladeSE와 함께 쓰도록 맞춥니다';
  if (netOnly(st)) sub = '한글패치를 다시 설치합니다';
  if (netUpd(st)) sub = '게임이 업데이트되어 일부만 한국어입니다';
  if (nnew) sub = netNewOn(st) ? '새 게임 버전 · 누르면 안전망을 다시 넣습니다' : '새 게임 버전(빌드 ' + (st.steam_build || '-') + ') · 번역 표 글을 한국어로 유지';
  if (S.busy) sub = (S.job.kind === 'restore' ? '되돌리는 중… ' : S.job.kind === 'reinstall' ? '다시 설치 중… ' : S.job.kind === 'net_only' ? '안전망 설치 중… ' : '설치 중… ') + (S.job.percent || 0) + '%';
  $('#installSub').textContent = sub;
  if (!S.busy && S.st) {
    let message = labels[st.state]?.[1] || '게임 상태를 확인해 주세요.';
    const latest = st.state === 'other_patch' && st.installed && st.installed.version === S.info.version;   // 위 상태 줄과 같게
    if (latest) message = '최신 한글패치가 적용되어 있습니다. 게임을 켜면 한국어로 나옵니다.';
    if (st.state === 'original') message = '[패치 설치하기]로 한글패치를 설치할 수 있습니다. 게임이 업데이트되면 다시 설치해 주세요.';
    if (st.state === 'unknown' && st.note) message = (/옛 빌드/.test(st.note) ? 'Steam에서 게임을 최신으로 업데이트해 주세요' : '이 게임 빌드용 한글패치 업데이트를 기다려 주세요') + ' (지금 빌드 ' + (st.steam_build || '-') + ')';   // 긴 안내는 한글패치 화면 「상태」 칸에
    if (st.state === 'patched') message = olderKr(st) ? '지금 설치된 판: ' + st.installed.version + '. [패치 설치하기]로 ' + S.info.version + ' 업데이트를 넣어 주세요.' : !st.kr_files ? '한국어 파일(KR-AOS_Korean)이 없습니다. [패치 설치하기]로 다시 넣어 주세요.' : st.backup ? '한글패치가 적용되어 있습니다. 게임을 켜면 한국어로 나옵니다.' : '한글패치가 적용되어 있지만 이 런처의 원본 백업이 없습니다. 되돌리려면 Steam 무결성 검사를 이용하세요.';
    if (reinst) message = '이미 설치되어 있습니다. 게임을 켜면 한국어로 나옵니다. 문제가 있으면 [다시 설치하기]';
    if (netNone(st)) message = st.net === 'other_kr' ? '다른 한글패치가 있어 안전망을 넣지 못했습니다. 푸는 방법은 「한글패치」 화면에 있습니다.' : netTell(st) ? '안전망은 넣지 않았습니다. 까닭과 푸는 방법은 「한글패치」 화면에 있습니다.' : '게임 옵션 → LANGUAGE 에서 「한국어」를 고르세요.';
    if (netOff(st)) message = '업데이트 안전망이 꺼졌습니다(Steam 파일 검사 등). [패치 설치하기]로 다시 켜 주세요.';
    if (seOff(st)) message = 'DefiladeSE가 있어 처음부터 한국어로 나오지 않을 수 있습니다. [패치 설치하기]를 한 번 눌러 주세요.';
    if (netOnly(st)) message = st.se ? '게임 파일이 원본으로 돌아갔습니다. [패치 설치하기]로 다시 설치해 주세요.' : '게임 파일이 원본으로 돌아가 번역 표 글만 한국어입니다. [패치 설치하기]로 다시 설치해 주세요.';
    if (runBad(st)) message = '지난 실행에서 일부 글이 영어로 남았습니다. 까닭과 할 일은 「한글패치」 화면에 있습니다.';
    if (netUpd(st)) message = '게임이 업데이트되어 일부만 한국어입니다. 새 판을 기다려 주세요 (지금 빌드 ' + (st.steam_build || '-') + ')';
    if (nnew) message = netNewOn(st) ? (st.net_run && st.net_run.text ? st.net_run.text : '다음 게임 실행에서 번역 표를 확인합니다') + ' · 정식 대응 판을 기다려 주세요'
      : '새 게임 버전(빌드 ' + (st.steam_build || '-') + ')입니다. [안전망만 설치]로 한글을 유지할 수 있습니다';
    foot(message, runBad(st) || netTell(st) || netOff(st) || netOnly(st) || netUpd(st) || nnew ? 'busy' : !latest && ['other_patch', 'unknown'].includes(st.state) || (st.state === 'patched' && !st.backup) ? 'busy' : BLOCKED.includes(st.state) || st.state === 'missing' ? 'bad' : 'ok');
  }
}

async function refresh(manual) {
  if (S.busy) return;
  if (manual && S.fail) await checkReady();
  S.st = null; showStatus();
  if (!S.fail) foot(manual ? 'Steam에서 게임 폴더를 찾아 상태를 확인하는 중…' : '설치 상태를 확인하는 중…', 'busy');
  if (manual) {
    const found = await api().find_game();
    if (found.result !== 'found') {
      S.st = { ...found, state: found.result };
      showStatus();
      await alertBox('Steam에서 게임을 찾지 못했습니다', found.reason || found.message);
      return;
    }
  }
  let st;
  try { st = await api().status(); } catch (e) {
    const p = screenProblem('설치 상태를 확인하지 못했습니다', '설치 상태를 확인하지 못했습니다. 런처를 닫고 다시 실행해 주세요.', e);
    st = { state: 'error', message: p.text, problem: p };
  }
  if (st.state === 'busy') return;
  S.st = st; showStatus();
}

/* ---------- 설치 / 되돌리기 */
function setBusy(v) {
  S.busy = v;
  ['#btnInstall', '#btnPath', '#pInstall', '#pRefresh', '#pVerify', '#sAuto', '#sBrowse', '#sImport'].forEach(s => $(s).disabled = v);
  showStatus();
}
function progress(pct) { $('#installBar').style.width = pct + '%'; $('#pBar').style.width = pct + '%'; }

// (v1.5.5) 「설치됨」 상태에서 버튼이 잠겨 고장처럼 보이던 것: 이 판이 이미 설치되어 원본 백업이 있으면 다시 설치할 수 있게
function reinstallable(st) {
  return !!(st && st.can_reinstall && !st.can_install);
}
function installKind() { return netNew(S.st) ? 'net_only' : reinstallable(S.st) ? 'reinstall' : 'install'; }

function blockedReason() {
  const st = S.st || {};
  if (st.can_install) return null;
  if (st.state === 'patched' && st.backup) return '한글패치가 이미 설치되어 있습니다.\n새로 설치하려면 원래대로 되돌린 뒤 설치해 주세요.';
  if (st.state === 'patched' && !st.backup) return '한글패치가 이미 적용되어 있습니다.\n원본 백업이 필요하면 [설정 › 원본 백업 등록]을 이용해 주세요.';
  if (st.state === 'other_patch') return '이전 버전 한글패치가 적용되어 있고 이 런처의 원본 백업이 없습니다.\n[설정 › 원본 백업 등록] 또는 Steam 게임 파일 무결성 검사 후 설치해 주세요.';
  if (st.state === 'unknown' && st.note) return st.note;   // (코드24)
  if (st.state === 'unknown' || st.state === 'missing') return 'Defilade 지원 원본 파일이 아닙니다.\nSteam에서 게임 파일 무결성 검사를 한 뒤 다시 설치해 주세요.';
  if (st.state === 'not_genuine') return st.reason || 'Steam 설치 확인에 실패했습니다.';
  return 'Defilade의 Steam 설치 상태를 먼저 확인해 주세요.';
}

async function run(kind, auto) {
  if (S.busy) return;
  if (!S.st) await refresh(false);
  if (kind === 'install') {
    const why = blockedReason();
    if (why) { await alertBox('설치할 수 없습니다', why); return; }
    if (!auto && !(await confirmBox('한글패치를 설치할까요?',
      '· 게임을 완전히 꺼 주세요. Steam은 켜서 로그인해 두세요.\n· 설치 전에 Steam에 게임 소유를 확인합니다.\n· Defilade.pck 에서 화면 글을 다루는 스크립트 97~98개를 고치고, 한국어 표·글꼴을 KR-AOS_Korean 폴더에 넣습니다.\n· 업데이트 안전망: Sentry DLL 을 kraos_sentry_orig.dll 로 이름만 바꿔 보존하고 그 자리에 한국어 로더를 둡니다.\n· 바뀌는 부분의 원본은 게임 폴더 안 "' + S.info.backup_dir + '" 폴더에 저장합니다.\n· pck 확인에 수십 초 걸릴 수 있습니다. 세이브는 건드리지 않습니다.\n· 설치 뒤 게임을 켜면 바로 한국어로 나옵니다.', '설치하기'))) return;
  } else if (kind === 'reinstall') {
    if (!reinstallable(S.st)) { await alertBox('다시 설치할 수 없습니다', blockedReason() || '설치 상태를 다시 확인해 주세요.'); return; }
    if (!(await confirmBox('같은 판을 다시 설치할까요?',
      '· 게임을 완전히 꺼 주세요. Steam은 켜서 로그인해 두세요.\n· 먼저 Steam 정품을 확인한 뒤, 백업해 둔 원본으로 되돌린 다음 같은 판(' + S.info.version + ')으로 처음부터 다시 설치합니다.\n· pck 확인에 2~5분 걸릴 수 있습니다. 세이브는 건드리지 않습니다.\n· 다시 설치가 실패하면 게임은 원본 상태로 남습니다. 그때는 [패치 설치하기]를 눌러 주세요.', '다시 설치하기'))) return;
  } else if (kind === 'net_only') {
    if (!netNew(S.st)) { await alertBox('안전망을 설치할 수 없습니다', (S.st && (S.st.net_only_reason || S.st.note)) || '설치 상태를 다시 확인해 주세요.'); return; }
    if (!(await confirmBox('안전망만 설치할까요?',
      '· 새 게임 버전(빌드 ' + (S.st.steam_build || '-') + ')이라 한글패치 정식 대응 전입니다. 일부 영어가 남을 수 있습니다.\n· Defilade.pck 는 건드리지 않습니다. Sentry DLL 을 kraos_sentry_orig.dll 로 이름만 바꿔 보존하고 그 자리에 한국어 로더를, KR-AOS_Korean 폴더에 한국어 표·글꼴을 넣습니다.\n· 게임을 켤 때 게임 번역 표가 이 판과 맞는지 확인하고, 맞지 않으면 한국어를 건너뛰고 원래 언어로 켭니다.\n· 게임을 완전히 꺼 주세요. 설치 전에 Steam에 게임 소유를 확인합니다.', '안전망만 설치'))) return;
  } else if (kind === 'restore' && !(await confirmBox('원래대로 되돌릴까요?', '백업해 둔 게임 원본 파일로 되돌리고 업데이트 안전망(Sentry DLL 이름)도 원래대로 돌립니다.', '되돌리기'))) return;
  let r;
  try { r = await api().start(kind); } catch (e) { r = { ok: false, error: screenProblem('작업을 시작하지 못했습니다', '작업을 시작하지 못했습니다. 런처를 닫고 다시 실행해 주세요.', e).text }; }
  if (!r.ok) { await alertBox('시작할 수 없습니다', r.error); await checkReady(); if (S.fail) showStatus(); return; }
  S.job = { kind, percent: 0 }; S.since = 0;
  $('#logBox').textContent = '';
  setBusy(true); progress(2);
  foot((kind === 'install' ? '설치' : kind === 'reinstall' ? '다시 설치' : kind === 'net_only' ? '안전망 설치' : kind === 'import' ? '원본 백업 등록' : kind === 'verify' ? 'Steam 정품 확인' : '되돌리기') + ' 중… 창을 닫지 마세요.', 'busy');
  poll(kind);
}

async function poll(kind) {
  const p = await api().progress(S.since);
  S.since = p.total; S.job.percent = p.percent;
  if (p.lines.length) {
    const box = $('#logBox');
    box.textContent += (box.textContent ? '\n' : '') + p.lines.join('\n');
    box.scrollTop = box.scrollHeight;
    foot(String(p.lines[p.lines.length - 1]).replace(/^\[진행\s+\d{1,3}%\]\s*/, ''), 'busy');   // 버튼에 % 가 있으니 [진행 N%] 뺌
  }
  progress(p.percent); showStatus();
  if (p.question && !S.asked) {
    S.asked = true;
    const yes = await confirmBox('확인이 필요합니다', p.question, '계속');
    await api().answer(yes);
    S.asked = false;
  }
  if (!p.done) { setTimeout(() => poll(kind), 400); return; }
  setBusy(false);
  setTimeout(() => progress(0), 900);
  if (p.ok && kind === 'verify') { $('#pOwner').textContent = '정품 확인됨 · ' + new Date().toLocaleTimeString(); await alertBox('정품 확인 완료', (p.lines[p.lines.length - 1] || 'Steam 계정의 Defilade 소유를 확인했습니다.').replace(/^\[진행 \d+%\]\s*/, '')); }
  else if (p.ok && kind === 'net_only') await alertBox('안전망 설치 완료', '업데이트 안전망을 설치했습니다.\nSteam에서 Defilade를 실행하면 바로 한국어로 나옵니다.\n번역이 있는 글은 한국어로, 게임 업데이트로 새로 생긴 글은 영어로 나옵니다. 결과는 다음에 런처를 열면 「직전 실행」으로 보입니다.');
  else if (p.ok) await alertBox(kind === 'install' ? '설치 완료' : kind === 'reinstall' ? '다시 설치 완료' : kind === 'import' ? '등록 완료' : '되돌리기 완료',
    kind === 'install' || kind === 'reinstall' ? (p.lines.filter(l => l.includes('[진행 100%]')).pop() || '한글패치를 설치했습니다.').replace(/^.*\[진행 100%\]\s*/, '').replace(/\. /g, '.\n') : kind === 'import' ? '원본 백업을 등록했습니다.\n이제 [원래대로 되돌리기]를 쓸 수 있습니다.' : '원래대로 되돌렸습니다.\n한글패치로 한 번이라도 켠 게임은 이제 영어로 나옵니다. 다른 언어로 하려면 게임 옵션 → LANGUAGE 에서 고르세요.');
  else await alertBox('작업을 마치지 못했습니다', p.error || '알 수 없는 오류');
  refresh(false);
}

/* ---------- 버튼 연결 */
$('#btnInstall').onclick = () => run(installKind());
$('#pInstall').onclick = () => run(installKind());
$('#pRestore').onclick = () => run('restore');
$('#pRefresh').onclick = () => refresh(true);
$('#pVerify').onclick = () => run('verify');
$('#btnPath').onclick = () => refresh(true);
$('#sAuto').onclick = () => refresh(true);
$('#sBrowse').onclick = async () => {
  const r = await api().browse();
  if (r.path) { foot('게임 폴더를 지정했습니다: ' + r.path); refresh(false); }
  else if (r.error) alertBox(r.steam_failed ? 'Steam 설치 확인 실패' : '게임 파일을 찾지 못했습니다', r.error);
};
const openF = async w => { const r = await api().open_folder(w); if (!r.ok) alertBox('열 수 없습니다', r.error); };
$('#sOpenGame').onclick = () => openF('game');
$('#sOpenBackup').onclick = () => openF('backup');
$('#sOpenLog').onclick = () => openF('log');
$('#sImport').onclick = async () => {
  if (S.busy) return;
  await alertBox('해당 없음', 'Defilade 런처는 원본 백업 등록이 필요 없습니다.'); return;
  const r = await api().import_backup();
  if (r.cancelled) return;
  if (!r.ok) { await alertBox('등록할 수 없습니다', r.error); return; }
  S.job = { kind: 'import', percent: 0 }; S.since = 0;
  $('#logBox').textContent = '';
  setBusy(true); progress(2);
  foot('원본 백업 등록 중… 창을 닫지 마세요.', 'busy');
  poll('import');
};

/* ---------- 화면 번역(2안) 켜기·끄기 */
function paintScreen2(r) { $('#sScreen2').textContent = '해당 없음'; $('#sScreen2Toggle').disabled = true; }
async function loadScreen2() { paintScreen2(); }
function paintMiss(r) { $('#sMiss').textContent = '해당 없음'; ['#sMissToggle', '#sMissOpen', '#sMissClear'].forEach(x => $(x).disabled = true); }
async function loadMiss() { paintMiss(); }

/* ---------- 런처 자기 업데이트 배너 (조회·받기는 Python 뒤 스레드가 하고, 여기서는 상태를 읽어 그리기만 한다) */
const UPD = { timer: null, action: '', tries: 0 };
function paintUpdate(u) {
  const bar = $('#updBar');
  if (!u || !u.show) { bar.hidden = true; return; }
  UPD.action = u.action || '';
  bar.hidden = false; bar.classList.toggle('bad', u.kind === 'bad');
  $('#updMsg').textContent = u.text;
  const b = $('#updBtn'); b.hidden = !u.button; b.textContent = u.button || '';
  $('#updCancel').hidden = !u.cancel;
  $('#updProg').style.width = (u.progress == null ? 0 : u.progress) + '%';
}
async function pollUpdate() {
  clearTimeout(UPD.timer);
  let u; try { u = await api().update_state(); } catch (_) { return; }
  paintUpdate(u);
  const live = u.phase === 'downloading' || u.phase === 'applying';
  if (live || (u.poll && ++UPD.tries < 20)) UPD.timer = setTimeout(pollUpdate, live ? 500 : 1000);
}
$('#updBtn').onclick = async () => {
  try {
    if (UPD.action === 'dismiss') await api().update_dismiss();
    else { const r = await api().update_start(); if (!r.ok) await alertBox('업데이트할 수 없습니다', r.error); }
  } catch (_) { foot('업데이트를 시작하지 못했습니다.', 'bad'); }
  UPD.tries = 0; pollUpdate();
};
$('#updCancel').onclick = async () => { try { await api().update_cancel(); } catch (_) {} };

/* ---------- 시작 */
function api() { return window.pywebview ? window.pywebview.api : window.DEMO_API; }
/* ---------- 런처 업데이트 뒤 패치 설치 자동 이어가기 
   조건 판단(업데이트 전 설치 여부·게임 실행 중·정품·원본 해시·게임 버전)은 런처 안에서 하고, 화면은 알림과 평소 설치 흐름만 맡는다. */
async function autoResume() {
  if (!S.info || !S.info.auto_install || S.busy || S.fail) return;
  let a; try { a = await api().auto_install(); } catch (_) { return; }
  try { UPD.tries = 0; pollUpdate(); } catch (_) {}
  if (!a || !a.run) { if (a && a.text) foot(a.text, 'bad'); return; }
  await run('install', true);
  while (S.busy) await new Promise(r => setTimeout(r, 800));
  try { await api().update_dismiss(); UPD.tries = 0; pollUpdate(); } catch (_) {}
}

async function start() {
  if (S.info || S.starting) return;
  S.starting = true;
  try {
    const info = await api().init();
    S.answered = true; S.fail = null;
    fillInfo(info); S.info = info;
    showStatus();   // 늦게 답이 왔으면 「연결되지 않았습니다」를 바로 지운다
    pollUpdate();
    loadCatalog();
    loadScreen2();
    loadMiss();
    await checkReady();
    await refresh(false);
    if (info.place_note) await alertBox('압축을 먼저 풀어 주세요', info.place_note);
    autoResume();
  } catch (e) {
    S.answered = true;
    S.fail = screenProblem('런처를 준비하지 못했습니다', '런처를 준비하지 못했습니다. 런처를 닫고 다시 실행해 주세요.', e);
    paintProblem();
    paintCatalog(window.LOCAL_CATALOG || [], 'local');
  } finally { S.starting = false; }
}
// 10초 안에 런처가 아무 답도 하지 않을 때만(이미 나온 이유는 덮지 않음). 늦게라도 답이 오면 start() 가 지운다.
setTimeout(() => {
  if (S.answered || S.fail) return;
  S.fail = screenProblem('런처 내부와 연결되지 않았습니다', '런처 내부와 연결되지 않았습니다. 창을 닫고 다시 실행해 주세요.');
  paintProblem();
}, 10000);
if (window.pywebview && window.pywebview.api && window.pywebview.api.init) start();
else window.addEventListener('pywebviewready', start);
if (location.search.includes('demo')) {  // 화면 미리보기용(런처에서는 쓰지 않음)
  const s = document.createElement('script'); s.src = 'demo.js'; s.onload = start; document.body.appendChild(s);
}

/* 홈의 다른 게임 목록은 소개 링크만 제공합니다. 설치는 Defilade 전용입니다. */
function paintCatalog(games, source) {
  $('#catalogSource').textContent = source === 'remote' ? '홈페이지 최신 목록' : source === 'remote_local' ? '홈페이지·기본 목록' : source === 'cache' ? '저장된 목록' : '기본 목록';
  $('#catalogList').innerHTML = games.map(g => '<button class="catalogRow" data-catalog="' + esc(g.slug) + '"><span>' + esc(g.name_ko || g.name_en) + '<small>' + esc(g.status_label) + ' · 패치 ' + esc(g.last_patch_date || '날짜 미등록') + '</small><small>적용 게임: ' + esc(g.game_version || '버전 미등록') + '</small></span><span class="cv">' + esc(g.version || '-') + '</span></button>').join('');
  $$('.catalogRow').forEach(button => button.onclick = async () => {
    try { await api().open_catalog_link(button.dataset.catalog); } catch (_) { foot('게임 소개를 열 수 없습니다.', 'bad'); }
  });
}
async function loadCatalog() {
  paintCatalog(window.LOCAL_CATALOG || [], 'local');
  try {
    const data = await api().catalog();
    if (!Array.isArray(data.games) || !data.games.length) throw new Error('empty catalog');
    paintCatalog(data.games, data.source);
  } catch (_) { paintCatalog(window.LOCAL_CATALOG || [], 'local'); }
}
