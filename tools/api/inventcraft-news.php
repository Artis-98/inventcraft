<?php
// Public endpoint: POST /inventcraft-news.php
//
// A model sent in from a News notice in InventCraft: the "your model on
// the loading screen" kind (core/news.py, _upload). The answers to other
// notices, stars and questions, go through inventcraft-feedback.php like
// any suggestion; only a notice that carries a file comes here.
//
// Body (JSON), as answer_message() makes it, plus the file:
//   kind "news", notice (its id), text, answer {tag, consent, text},
//   version, os, file {name, data}: data the .icpart, base64 encoded.
//
// The file is checked to be an InventCraft part (a zip holding a
// manifest.json that says so), kept under a random name in
// uploads/news-projects/, which serves nothing to anyone (its .htaccess,
// uploads-news-projects.htaccess here, denies all), and a card goes on
// the admin board under "Community models for the loading screen"
// (task 458) with who to credit and whether they agreed to be shown.
// tools/news.py inbox brings the files home over FTP.
//
// GET answers with the limits, so a check can see the page is there and
// what it will take, without sending anything.
//
// Lives in the InventCraft repository at tools/api/, uploaded to the root
// of api.iiteg.com beside inventcraft-feedback.php, whose config.php it
// shares.

header('Access-Control-Allow-Origin: *');
header('Access-Control-Allow-Methods: GET, POST, OPTIONS');
header('Access-Control-Allow-Headers: Content-Type');
header('Content-Type: application/json; charset=utf-8');

const NEWS_PARENT = 458;
const NEWS_PER_HOUR = 3;
const NEWS_FILE_BYTES = 25000000;

function news_out(int $code, array $body): void {
    http_response_code($code);
    echo json_encode($body, JSON_UNESCAPED_UNICODE);
    exit;
}

function news_ini_bytes(string $key): int {
    $v = trim((string)ini_get($key));
    if ($v === '' || $v === '-1') return PHP_INT_MAX;
    $n = (int)$v;
    switch (strtolower(substr($v, -1))) {
        case 'g': $n *= 1024;
        case 'm': $n *= 1024;
        case 'k': $n *= 1024;
    }
    return $n;
}

// manifest.json from inside the zip, read by hand: this host's PHP has no
// ZipArchive, and four bytes of "PK" said nothing about what was sent
function news_manifest(string $path): ?array {
    if (class_exists('ZipArchive')) {
        $zip = new ZipArchive();
        if ($zip->open($path) !== true) return null;
        $text = $zip->getFromName('manifest.json');
        $zip->close();
        $out = json_decode((string)$text, true);
        return is_array($out) ? $out : null;
    }
    $data = (string)@file_get_contents($path);
    // the central directory names every entry, with where its header is
    $end = strrpos($data, "PK\x05\x06");
    if ($end === false || strlen($data) < $end + 22) return null;
    $dir = unpack('vdisk/vstart/vhere/vcount/Vsize/Voffset', substr($data, $end + 4, 16));
    $at = $dir['offset'];
    for ($i = 0; $i < $dir['count'] && $at + 46 <= strlen($data); $i++) {
        if (substr($data, $at, 4) !== "PK\x01\x02") return null;
        $c = unpack('vmade/vneed/vflags/vmethod/vtime/vdate/Vcrc/Vcsize/Vusize/vnlen/velen/vclen/vdisk/viattr/Veattr/Vlocal',
                    substr($data, $at + 4, 42));
        $name = substr($data, $at + 46, $c['nlen']);
        $at += 46 + $c['nlen'] + $c['elen'] + $c['clen'];
        if ($name !== 'manifest.json') continue;
        if ($c['usize'] > 1000000 || $c['csize'] > 1000000) return null;
        $local = $c['local'];
        if (substr($data, $local, 4) !== "PK\x03\x04") return null;
        $l = unpack('vnlen/velen', substr($data, $local + 26, 4));
        $body = substr($data, $local + 30 + $l['nlen'] + $l['elen'], $c['csize']);
        if ($c['method'] === 8) {
            $body = function_exists('gzinflate') ? @gzinflate($body) : false;
        } elseif ($c['method'] !== 0) {
            return null;
        }
        if (!is_string($body) || strlen($body) !== $c['usize']) return null;
        $out = json_decode($body, true);
        return is_array($out) ? $out : null;
    }
    return null;
}

$method = $_SERVER['REQUEST_METHOD'] ?? '';
if ($method === 'OPTIONS') {
    http_response_code(204);
    exit;
}
// the base64 of the file, a third bigger, has to fit the request
$room = min(NEWS_FILE_BYTES,
            (int)(news_ini_bytes('post_max_size') * 3 / 4) - 100000);
if ($method === 'GET') {
    news_out(200, ['ok' => true, 'max_bytes' => $room,
                   'types' => ['.icpart'], 'per_hour' => NEWS_PER_HOUR]);
}
if ($method !== 'POST') news_out(405, ['error' => 'GET or POST only']);

require_once __DIR__ . '/config.php';

// a few an hour from one address, counted in a file outside the web root
$ip = (string)($_SERVER['REMOTE_ADDR'] ?? '');
$stamp = sys_get_temp_dir() . '/inventcraft-news-' . hash('sha256', $ip) . '.json';
$recent = [];
if (is_file($stamp)) {
    $recent = json_decode((string)@file_get_contents($stamp), true) ?: [];
}
$now = time();
$recent = array_values(array_filter($recent, static fn($t) => $now - (int)$t < 3600));
if (count($recent) >= NEWS_PER_HOUR) {
    news_out(429, ['error' => 'too many from here; try again in an hour']);
}

$raw = file_get_contents('php://input', false, null, 0,
                         (int)(NEWS_FILE_BYTES * 4 / 3) + 200000);
$in = json_decode((string)$raw, true);
unset($raw);
if (!is_array($in)) news_out(400, ['error' => 'send JSON']);

$notice = mb_substr(preg_replace('/[^0-9A-Za-z.\-_]/', '', (string)($in['notice'] ?? '')), 0, 80);
$answer = is_array($in['answer'] ?? null) ? $in['answer'] : [];
$tag = trim(preg_replace('/\s+/', ' ', (string)($answer['tag'] ?? '')));
$consent = !empty($answer['consent']);
$note = trim((string)($answer['text'] ?? ''));
$version = mb_substr(preg_replace('/[^0-9A-Za-z.\- ]/', '', (string)($in['version'] ?? '')), 0, 40);
$os = mb_substr(preg_replace('/[^0-9A-Za-z.\-_ ()]/', '', (string)($in['os'] ?? '')), 0, 80);
if ($notice === '') news_out(422, ['error' => 'which notice is this for?']);
if ($tag === '' || mb_strlen($tag) > 80) {
    news_out(422, ['error' => 'say how to credit you, up to 80 characters']);
}
if (!$consent) news_out(422, ['error' => 'tick the box to say it may be shown']);
if (mb_strlen($note) > 4000) $note = mb_substr($note, 0, 4000);

$file = is_array($in['file'] ?? null) ? $in['file'] : [];
$name = basename((string)($file['name'] ?? ''));
$data = base64_decode((string)($file['data'] ?? ''), true);
unset($in, $file);
if (strtolower(pathinfo($name, PATHINFO_EXTENSION)) !== 'icpart') {
    news_out(422, ['error' => 'send a part (.icpart)']);
}
if ($data === false || $data === '') news_out(422, ['error' => 'the file is missing']);
if (strlen($data) > NEWS_FILE_BYTES) news_out(413, ['error' => 'the file is too big']);
// an InventCraft part is a zip with a manifest.json that says it is a part
if (strncmp($data, "PK\x03\x04", 4) !== 0) news_out(422, ['error' => 'that is not an InventCraft part']);

$folder = __DIR__ . '/uploads/news-projects';
if (!is_dir($folder) && !@mkdir($folder, 0755, true)) news_out(500, ['error' => 'unavailable']);
$kept = gmdate('Ymd-His') . '-' . bin2hex(random_bytes(6)) . '.icpart';
if (@file_put_contents("$folder/$kept", $data) === false) news_out(500, ['error' => 'unavailable']);
unset($data);
$manifest = news_manifest("$folder/$kept");
if (!is_array($manifest)
        || ($manifest['format'] ?? '') !== 'InventCraft'
        || strtolower((string)($manifest['type'] ?? '')) !== 'part') {
    @unlink("$folder/$kept");
    news_out(422, ['error' => 'that is not an InventCraft part']);
}

$size = filesize("$folder/$kept");
$title = 'Model: ' . mb_substr($tag, 0, 60) . ' - ' . mb_substr($name, 0, 120);
$description = "Sent from the News popup in InventCraft"
             . ($version !== '' ? " $version" : '')
             . ($os !== '' ? " on $os" : '') . ", for notice $notice.\n"
             . "Credit as: $tag\n"
             . "May be shown on the loading screen and website with this credit: yes\n"
             . "File: $name (" . number_format($size / 1024, 0) . " KB), kept on the server as uploads/news-projects/$kept\n"
             . "Fetch it with: python tools/news.py inbox"
             . ($note !== '' ? "\n\nTheir note:\n$note" : '');

try {
    $pdo = db();
    $parent = $pdo->prepare('SELECT space_id FROM ws_tasks WHERE id = ?');
    $parent->execute([NEWS_PARENT]);
    $spaceId = $parent->fetchColumn();
    if ($spaceId === false) news_out(500, ['error' => 'unavailable']);
    $st = $pdo->prepare(
        'INSERT INTO ws_tasks (space_id, title, description, status, priority, due_date, parent_id, sort_order, project_no, item_no)
         VALUES (?, ?, ?, ?, ?, NULL, ?, 0, NULL, NULL)'
    );
    $st->execute([$spaceId, mb_substr($title, 0, 500), $description,
                  'todo', 'low', NEWS_PARENT]);
    $recent[] = $now;
    @file_put_contents($stamp, json_encode($recent));
    news_out(200, ['ok' => true]);
} catch (Throwable $e) {
    error_log('inventcraft-news: ' . $e->getMessage());
    @unlink("$folder/$kept");
    news_out(500, ['error' => 'unavailable']);
}
