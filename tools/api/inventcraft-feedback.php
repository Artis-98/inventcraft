<?php
// Public endpoint: POST /inventcraft-feedback.php
//
// The Suggest button in InventCraft. A suggestion or a problem report
// lands on the admin board as a card under "Reddit suggestions" (task 73),
// priority low, so it is on the board for us and off the public "Coming
// next" list until somebody decides to promise it.
//
// Body (JSON): kind ("suggestion" or "problem"), text, email (optional),
// version, os, and images (optional): up to three {name, data}, data the
// PNG or JPEG base64 encoded. Nothing else is stored. A few per hour from
// one address, and short, so the board cannot be flooded.
//
// Pictures are checked to be what they say (a real PNG or JPEG of a sane
// size), saved under a random name in uploads/feedback/ and linked from
// the card. The folder carries an .htaccess (uploads-feedback.htaccess
// here) that lists nothing and serves pictures only.
//
// Lives in the InventCraft repository at tools/api/, uploaded to the root of
// api.iiteg.com beside inventcraft-upcoming.php, whose config.php it shares.

header('Access-Control-Allow-Origin: *');
header('Access-Control-Allow-Methods: POST, OPTIONS');
header('Access-Control-Allow-Headers: Content-Type');
header('Content-Type: application/json; charset=utf-8');
if (($_SERVER['REQUEST_METHOD'] ?? '') === 'OPTIONS') {
    http_response_code(204);
    exit;
}
if (($_SERVER['REQUEST_METHOD'] ?? '') !== 'POST') {
    http_response_code(405);
    echo json_encode(['error' => 'POST only']);
    exit;
}

require_once __DIR__ . '/config.php';

const FEEDBACK_PARENT = 73;
const FEEDBACK_PER_HOUR = 6;
const FEEDBACK_MAX_PICTURES = 3;
const FEEDBACK_PICTURE_BYTES = 2000000;
const FEEDBACK_PICTURE_SIDE = 4000;
const FEEDBACK_PICTURE_URL = 'https://api.iiteg.com/uploads/feedback/';

function fb_out(int $code, array $body): void {
    http_response_code($code);
    echo json_encode($body, JSON_UNESCAPED_UNICODE);
    exit;
}

// a few an hour from one address, counted in a file outside the web root
$ip = (string)($_SERVER['REMOTE_ADDR'] ?? '');
$stamp = sys_get_temp_dir() . '/inventcraft-feedback-' . hash('sha256', $ip) . '.json';
$recent = [];
if (is_file($stamp)) {
    $recent = json_decode((string)@file_get_contents($stamp), true) ?: [];
}
$now = time();
$recent = array_values(array_filter($recent, static fn($t) => $now - (int)$t < 3600));
if (count($recent) >= FEEDBACK_PER_HOUR) {
    fb_out(429, ['error' => 'too many from here; try again in an hour']);
}

// room for three pictures, base64 encoded, and the words
$raw = file_get_contents('php://input', false, null, 0, 9000000);
$in = json_decode((string)$raw, true);
if (!is_array($in)) fb_out(400, ['error' => 'send JSON']);

$text = trim((string)($in['text'] ?? ''));
if ($text === '' || mb_strlen($text) > 4000) {
    fb_out(422, ['error' => 'the message must be 1 to 4000 characters']);
}
$kind = (($in['kind'] ?? '') === 'problem') ? 'problem' : 'suggestion';
$email = trim((string)($in['email'] ?? ''));
if ($email !== '' && !filter_var($email, FILTER_VALIDATE_EMAIL)) $email = '';
$version = mb_substr(preg_replace('/[^0-9A-Za-z.\- ]/', '', (string)($in['version'] ?? '')), 0, 40);
$os = mb_substr(preg_replace('/[^0-9A-Za-z.\-_ ()]/', '', (string)($in['os'] ?? '')), 0, 80);

// the pictures: each checked to be a real PNG or JPEG before it is kept
$pictures = [];
$images = $in['images'] ?? [];
if (!is_array($images)) $images = [];
if (count($images) > FEEDBACK_MAX_PICTURES) {
    fb_out(422, ['error' => 'at most ' . FEEDBACK_MAX_PICTURES . ' pictures']);
}
foreach ($images as $image) {
    $data = base64_decode((string)($image['data'] ?? ''), true);
    if ($data === false || $data === '' || strlen($data) > FEEDBACK_PICTURE_BYTES) {
        fb_out(422, ['error' => 'a picture is missing or too big']);
    }
    $info = @getimagesizefromstring($data);
    $type = $info[2] ?? 0;
    $ext = $type === IMAGETYPE_PNG ? 'png' : ($type === IMAGETYPE_JPEG ? 'jpg' : '');
    $magic = $ext === 'png' ? "\x89PNG" : ($ext === 'jpg' ? "\xFF\xD8\xFF" : '');
    if ($ext === '' || strncmp($data, $magic, strlen($magic)) !== 0
            || ($info[0] ?? 0) < 1 || ($info[1] ?? 0) < 1
            || $info[0] > FEEDBACK_PICTURE_SIDE || $info[1] > FEEDBACK_PICTURE_SIDE) {
        fb_out(422, ['error' => 'pictures must be PNG or JPEG']);
    }
    $pictures[] = [$data, $ext];
}

$first = preg_replace('/\s+/', ' ', $text);
$title = ($kind === 'problem' ? 'Problem: ' : 'Suggestion: ')
       . mb_substr($first, 0, 80) . (mb_strlen($first) > 80 ? '...' : '');
$description = "From the Suggest button in InventCraft"
             . ($version !== '' ? " $version" : '')
             . ($os !== '' ? " on $os" : '') . ".\n"
             . ($email !== '' ? "Reply to: $email\n" : "No email given.\n")
             . "\n" . $text;

// kept only once the message itself is sure to go on the board
$links = [];
if ($pictures) {
    $folder = __DIR__ . '/uploads/feedback';
    if (!is_dir($folder) && !@mkdir($folder, 0755, true)) {
        fb_out(500, ['error' => 'unavailable']);
    }
    foreach ($pictures as [$data, $ext]) {
        $name = bin2hex(random_bytes(16)) . '.' . $ext;
        if (@file_put_contents("$folder/$name", $data) === false) {
            fb_out(500, ['error' => 'unavailable']);
        }
        $links[] = FEEDBACK_PICTURE_URL . $name;
    }
    $description .= "\n\nPictures:\n" . implode("\n", $links);
}

try {
    $pdo = db();
    $parent = $pdo->prepare('SELECT space_id FROM ws_tasks WHERE id = ?');
    $parent->execute([FEEDBACK_PARENT]);
    $spaceId = $parent->fetchColumn();
    if ($spaceId === false) fb_out(500, ['error' => 'unavailable']);
    $st = $pdo->prepare(
        'INSERT INTO ws_tasks (space_id, title, description, status, priority, due_date, parent_id, sort_order, project_no, item_no)
         VALUES (?, ?, ?, ?, ?, NULL, ?, 0, NULL, NULL)'
    );
    $st->execute([$spaceId, mb_substr($title, 0, 500), $description,
                  'todo', 'low', FEEDBACK_PARENT]);
    $recent[] = $now;
    @file_put_contents($stamp, json_encode($recent));
    fb_out(200, ['ok' => true]);
} catch (Throwable $e) {
    error_log('inventcraft-feedback: ' . $e->getMessage());
    fb_out(500, ['error' => 'unavailable']);
}
