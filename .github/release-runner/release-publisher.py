#!/usr/bin/env python3
"""release-publisher - releasing from the dashboard (TagPulse migrations 187-191). ONE program, two homes.

WHY (2026-10-28, case staged-release-1028; plan Docs/60-Updates/RELEASE_FROM_DASHBOARD_PLAN_2026-10-28.md): the owner
wants to prepare and sign a release on the signing PC and do everything else from the dashboard - "we click to send it
to git, codeberk and our server, it will confirm all got it". The dashboard only queues a request (187,
request_release_publish - super admin with the phone code).
NO RELEASE FILE EVER CROSSES THE HETZNER HOST (owner 2026-10-28: "please not download from hetzer at all... because we
might hit trafic when users use the relay server for the remote desktop"): its line carries TagIO's remote-desktop
relay. And NO NEW KEY (owner 2026-10-28: "i prefer to use the existing keys and not use new"): the files wait under
WAIT_PREFIX/ in the feed's own R2 bucket (WAIT_BUCKET - our download server serves feed/ only, so no PC can reach them);
a GitHub Actions run of RUNNER_WORKFLOW in the feed repository RUNNER_REPO moves them; the Hetzner host only gives the
orders and reads small answers.

On the Hetzner host (root; its GITHUB_TOKEN - Contents read/write on the feed repository only, the key it already had -
starts the runner with a repository_dispatch and reads the runner's answers):
  register                  called over SSH by pre_release.bat with the release's LIST on stdin (the files themselves
                            went from the signing PC straight to the waiting area): check the list, order the runner to
                            check the files and the signature the way a PC does, register the release as WAITING
                            (187 release_job_register). Publishes nothing.
  ready                     the runner's workflow and program are in the feed repository and the key reads them
                            (install.sh asks this before it switches the job over).
  run                       root's cron, every minute: heartbeat, then at most ONE queued request:
                              send_in_steps - the package BESIDE the current one + stable/rollout-v2.json
                              to_everyone   - the ordinary publish (lists, packages, old ones removed, rollout file gone)
                              to_beta       - the ordinary publish into the BETA lists (189: a version ending in b)
                              pull_back     - (284, job 7) the newest stable release given to everyone leaves the lists:
                                              the release given to everyone before it is published again from its
                                              waiting copy, exactly as it was then (its package back, the other gone)
                            ordered to the runner; then every place is read back FROM HERE by fingerprints only (file
                            lists of GitHub and Codeberg, the size-free HEAD of our download server) - no file.
                              remove        - a release that was never sent (191): the runner deletes every file of
                                              the version in the waiting area; then it is off the pop-up's list.
                            A send is done when GitHub and our download server confirmed (migration 315, the server's one
                            rule: private.release_is_out). When no press waits and Codeberg alone still lacks a release,
                            the spare copy is finished here by itself (finish_spare, job 11).
In the runner (a GitHub Actions run; its own token pushes to GitHub, the Codeberg and R2 keys are the feed repository's
secrets - all given as RP_KEY_* variables):
  runner                    one order (RP_ORDER ...): fetch the release from the waiting area, check it, and for a send
                            put it on GitHub, our download server (R2) and Codeberg (PLACES) and read each back;
                            answers on RESULTS_BRANCH (Answers). Every place on its own (job 8, 2026-12-19): a place
                            that breaks down is marked failed and the next one is still sent to - the request is done
                            only when all three confirm, and the press repeated completes it. Only a place whose guard
                            says no (NotForThisPlace) leaves the places after it as they are. Codeberg is published
                            from its file list alone (GitPlace._publish_by_list): no package is downloaded first.
                            Job 9 (the same day): the two Codeberg pushes compare no file with another
                            (pack.window=0) - over https git sends every push "thin", compared with the place's old
                            files, which a copy of the file list alone does not hold.
                            A release that went out removes the waiting copies of the older ones of its channel - all
                            but the copy of the release the three places named before it (job 7: a pull back needs it);
                            a remove deletes every waiting file of its version and lists the folder again (empty).
                            A pull back names the version that leaves (RP_VERSION) and the waiting copy of the release
                            that comes back by its upload (release.yml carries one version): the runner finds its
                            folder, checks it as for a send, and changes a place only while it names one of the two.
                            While it works it tells how far it is (job 10, 2026-12-25, class Progress).

How far a request is (job 10, 2026-12-25, migration 307; the owner after a send: "i dont see anything for a lot of time ...
can we display something so we know it is working and it is not stack?"): the runner tells each step as it begins and ends,
the Hetzner host hands it to the dashboard with a sign of life at every look (every POLL_S seconds). None of it can stop,
slow or change a release: what cannot be told is left out. A request the host's job left behind (the server restarted in
the middle) is marked failed at its next run - before, it stood "running" for ever and every further press was refused.

The spare copy (job 11, 2026-12-27, migration 315; the owner over a send that had failed at Codeberg alone: "it propose to
resend it", "we NEED TO KNOW THAT CODEBERG failed"): a PC asks GitHub, then our download server, and Codeberg only when neither
answers, so such a release is out. This job looks at Codeberg again until it answers steadily, gives the runner the same order
once more - a place that holds the release says so - and writes Codeberg's line alone. The server says which send is owed: never
an older one, a withdrawn or a stopped release.

Signed in from the first request (job 12, the same day; both homes): git shows its key only when a place asks for it, and a public
place asks nobody who only reads - so Codeberg was read as a stranger. It serves strangers apart, and that line was what failed
on 2026-12-27: from our server 0 of 4 reads answered as a stranger, 4 of 4 signed in, in 0.3 seconds.
  make-pinned-ca            write the CA file of the pinned roots (the 5 key pins of package_signature.cpp) from the
                            system bundle; the signature check accepts a chain only if it ends at one of them.

E-mails to the owner per request (Resend, as /root/tagpulse-health-alert.sh) are HELD - off until the owner wants them
(2026-10-29); RP_MAIL=on switches them on. The request names the job: the mail service's front door refuses Python's
own name ("error code: 1010", 2026-10-29). Python standard library only;
osslsigncode + openssl + git from apt (in the runner).
"""
import base64
import datetime
import fcntl
import hashlib
import http.client
import hmac
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

JOB_VERSION = '12 (2026-12-27, reads Codeberg signed in; finishes the spare copy there by itself; tells how far it is; every place on its own; pull back; e-mails held)'
# The three places, in the order they are sent to and reported (job 8, 2026-12-19). It is the order a PC asks them
# (Core/service-engine/update_urls.h: GitHub, our download server, Codeberg): the places most PCs read come first,
# the outside third place last. One list for the runner and for the Hetzner host.
PLACES = ('github', 'r2', 'codeberg')
# The place no release waits for (migration 315): what is missing there is sent again by itself (finish_spare). It is looked at
# first: SPARE_ROUNDS times, both of its doors, each answer within SPARE_LIMIT_S.
SPARE = 'codeberg'
SPARE_ROUNDS, SPARE_LIMIT_S, SPARE_PAUSE_S = 3, 5, float(os.environ.get('RP_SPARE_PAUSE_S', '5'))
SPARE_BEAT_S = 60               # while the copy is on its way this job says so often that it is alive
# The steps of a request the dashboard shows (utils/releaseProgress.ts names them): the host's own are 'runner' (our runner
# at GitHub gets ready) and 'readback' (this host looks at the places itself), the others are told by the runner.
RUNNER_STEPS = ('fetch', 'check') + PLACES + ('tidy', 'remove')
STEP_STATES = ('sending', 'reading', 'ok', 'failed', 'not started')
TOLD_LIMIT_S, TOLD_MISSES = 8, 2        # one report's connection may wait this long; after this many that failed no more is tried
HOME = os.environ.get('RP_HOME', '/root/release-publisher')
KEYS_FILE = os.environ.get('RP_KEYS', os.path.join(HOME, 'keys.env'))
PINNED_CA = os.environ.get('RP_PINNED_CA', os.path.join(HOME, 'pinned-roots.pem'))
# The waiting area: WAIT_PREFIX/<version>/<upload>/ in the feed's bucket. Our download server (tools\feed-worker) serves
# only keys starting feed/, the bucket has no other public address - so a waiting release reaches no PC.
WAIT_BUCKET = os.environ.get('RP_WAIT_BUCKET', 'tagpulse-feed')
WAIT_PREFIX = 'waiting'                              # = $script:ReleaseWaitingPrefix in tools\release_waiting.ps1
RUNNER_REPO = os.environ.get('RP_RUNNER_REPO', 'gkal/tagpulse-updates')   # the feed repository
RUNNER_WORKFLOW = '.github/workflows/release.yml'     # = supa-ops/release-runner/.github/workflows/release.yml
RUNNER_WORKFLOW_NAME = 'release'                      # its name: line - GitHub lists a file it cannot read by its path
RUNNER_PROGRAM = '.github/release-runner/release-publisher.py'   # this file, put there by setup_runner.py
RUNNER_EVENT = 'tagpulse-release'                    # the repository_dispatch type release.yml listens to
RESULTS_BRANCH = 'release-results'                   # the runner's answers: a branch no PC reads
GITHUB_API = os.environ.get('RP_GITHUB_API', 'https://api.github.com')
RESULT_FILE = os.environ.get('RP_RESULT', 'result.json')
# GitHub ends a run 25 minutes after it began (release.yml), and a run begins no later than start_by: the host's wait
# outlasts both, so when it gives up the run is over.
RUNNER_WAIT_S = int(os.environ.get('RP_RUNNER_WAIT_S', '2400'))
ORDERS = ('check', 'send_in_steps', 'to_everyone', 'to_beta', 'remove', 'pull_back')
# The presses after which the lists name exactly the release published (the rollout file of the steps is gone).
WHOLE_LISTS = ('to_everyone', 'pull_back')
# The runner's keys (RP_KEY_<name>: its own token as GITHUB_TOKEN, the rest the feed repository's secrets). Never
# printed; the run's log is masked by GitHub as well.
RUNNER_KEYS = ('GITHUB_TOKEN', 'CODEBERG_TOKEN', 'R2_ENDPOINT', 'R2_BUCKET', 'R2_FEED_PREFIX', 'R2_ACCESS_KEY_ID',
               'R2_SECRET_ACCESS_KEY', 'R2_PUBLIC_BASE', 'GITHUB_REMOTE', 'CODEBERG_REMOTE')
DB_CONTAINER = os.environ.get('RP_DB_CONTAINER', 'supabase-db')   # exact name: three Supabase stacks share this host
DB_USER = os.environ.get('RP_DB_USER', 'supabase_admin')
LOCK_FILE = os.environ.get('RP_LOCK', '/run/lock/release-publisher.lock')   # register and run never overlap
MAIL_ENV = os.environ.get('RP_MAIL_ENV', '/root/supabase/docker/.env')
# E-mails are held (owner 2026-10-29: "we dont need them for the time been because we will be here and looking what is
# going on. so no email for that time please hold them for later on"): none is sent unless RP_MAIL=on.
MAIL_ON = os.environ.get('RP_MAIL', 'off') == 'on'
MAIL_TO = 'info@tagpulse.ai'
MAIL_FROM = 'TagPulse Releases <alerts@tagpulse.ai>'
MAIL_API = os.environ.get('RP_MAIL_API', 'https://api.resend.com/emails')
ROLLOUT_FILE = 'rollout-v2.json'            # = kRolloutFileName in Core/service-engine/staged_rollout.h
REGISTRY_NUMBER = '069222103000'            # = kCompanyRegistryNumber in Core/shared-utils/src/package_signature.cpp
# = kRootKeyPins in package_signature.cpp: SHA-256 of each pinned root's public key (SubjectPublicKeyInfo).
ROOT_KEY_PINS = {
    '348767cdad3bdd28b2b8dd5351aec30c68cec5cd69d276df3827dbc4f5806464',  # SSL.com EV Root Certification Authority ECC
    '7cd67c248f69d83fc2f9bb01dcb1f7ad67a363d046043796d0984c3a231f6bb0',  # SSL.com EV Root Certification Authority RSA R2
    '42a807cec5ae9c0f03b40ca043ac70468b5219bd75cc5bbea51d921dd100156f',  # SSL.com EV Root Certification Authority RSA
    '272e471daded5c939599be3f826de3b8fdc5343562949b2f6d513c6526be3b66',  # SSL.com Code Signing ECC Root CA 2022
    'a828d6f2e0162f2e43463c1e97c1315510caca765ae2e6e53fd3eabbd2e1ad00',  # SSL.com Code Signing RSA Root CA 2022
}
SYSTEM_CA = '/etc/ssl/certs/ca-certificates.crt'
VERSION_RE = re.compile(r'^[0-9]+\.[0-9]+\.[0-9]+b?$')
TIME_RE = re.compile(r'^20[0-9]{2}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]{1,6})?\+00:00$')     # now_text's own shape
# What a release copy holds (written by pre_release.bat), relative to its folder. packages/ = the per-component
# tree; the setup installer is NOT part of it - it is published with `updater --setup` as before.
TOP_FILES = ('manifest.pb', 'manifest.textproto', 'manifest-v2.json', 'updater_versions.md')


class Refused(Exception):
    """A check said no. The message is shown to the owner as it is."""


class NoAnswer(Refused):
    """GitHub could not be reached, or its answer broke off on the way: nothing is known, the next look may get it."""


class NotForThisPlace(Refused):
    """A place's guard said no: what the place holds now does not allow this request (feed_guard, pull_back_guard).
    It is not a breakdown of the place. The places after it are left as they are (job 8): the request does not fit
    the places as they stand, and one version must never be given with two different packages. Every other trouble
    of a place - it cannot be reached, a transfer breaks, it reads back differently - is that place's alone, and the
    other places are still sent to."""


def log(msg):
    print(f'{datetime.datetime.now(datetime.timezone.utc):%Y-%m-%dT%H:%M:%SZ} {msg}', flush=True)


def run(args, cwd=None, check=True, secret=None, timeout=900, env=None, text_in=None):
    """env: variables added to this process's own for the call. text_in: given to the program as its input."""
    p = subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=timeout, input=text_in,
                       env=dict(os.environ, **env) if env else None)
    if check and p.returncode != 0:
        text = (p.stderr or p.stdout or '').strip()
        if secret:
            text = text.replace(secret, '<key>')
        raise Refused(f'{os.path.basename(args[0])} failed: {text[-400:]}')
    return p


def now_text():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='milliseconds')


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def fingerprints_file(path):
    """(sha256, git blob sha1, md5) of a file: the git blob is what GitHub's and Codeberg's file lists name, the md5 is
    the ETag R2 gives a file put in one piece - so the Hetzner host can read a place back without the file."""
    size = os.path.getsize(path)
    s, g, m = hashlib.sha256(), hashlib.sha1(f'blob {size}\0'.encode()), hashlib.md5()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            s.update(chunk)
            g.update(chunk)
            m.update(chunk)
    return s.hexdigest(), g.hexdigest(), m.hexdigest()


def version_key(v):
    return tuple(int(x) for x in re.sub(r'[a-z]$', '', v).split('.')) + ((ord(v[-1]) - 96,) if v[-1:].isalpha() else (0,))


def channel_of(version):
    """The feed folder a release goes to: a version ending in 'b' is a beta (prepare_update_feed.ps1 -BetaSuffix), the
    others are stable. The same rule as 189's request_release_publish and the dashboard."""
    return 'beta' if version.endswith('b') else 'stable'


def read_keys():
    keys = {}
    if os.path.exists(KEYS_FILE):
        if os.stat(KEYS_FILE).st_mode & 0o077:
            raise Refused(f'{KEYS_FILE} can be read by others than root - chmod 600 it first')
        for line in open(KEYS_FILE, encoding='utf-8'):
            line = line.strip()
            if line and not line.startswith('#') and '=' in line:
                k, v = line.split('=', 1)
                keys[k.strip()] = v.strip().strip('"')
    return keys


def keys_from_env():
    """The runner's keys: the repository's secrets, handed to the run as RP_KEY_<name> (release.yml)."""
    return {k: os.environ[f'RP_KEY_{k}'] for k in RUNNER_KEYS if os.environ.get(f'RP_KEY_{k}')}


# ---------------------------------------------------------------------------------------------------------- database
def sql_text(value):
    if value is None:
        return 'NULL'
    value = str(value)
    tag = 'rp' + secrets.token_hex(4)
    while f'${tag}$' in value:
        tag = 'rp' + secrets.token_hex(4)
    return f'${tag}${value}${tag}$'


def db(sql, timeout=120):
    p = subprocess.run(['docker', 'exec', '-i', DB_CONTAINER, 'psql', '-U', DB_USER, '-d', 'postgres', '-X', '-q', '-t',
                        '-A', '-v', 'ON_ERROR_STOP=1'], input=sql, capture_output=True, text=True, timeout=timeout)
    if p.returncode != 0:
        raise Refused(f'database: {(p.stderr or p.stdout).strip()[-300:]}')
    return p.stdout.strip()


def db_json(sql):
    out = db(sql)
    return json.loads(out) if out else None


# ------------------------------------------------------------------------------------------------- the signature check
def pinned_ca_text():
    """The roots from the system bundle whose key pin is one of ROOT_KEY_PINS."""
    pems = re.findall(r'-----BEGIN CERTIFICATE-----.+?-----END CERTIFICATE-----', open(SYSTEM_CA).read(), re.S)
    found = []
    for pem in pems:
        p = subprocess.run(['openssl', 'x509', '-pubkey', '-noout'], input=pem, capture_output=True, text=True)
        if p.returncode != 0:
            continue
        der = subprocess.run(['openssl', 'pkey', '-pubin', '-outform', 'DER'], input=p.stdout.encode(), capture_output=True)
        if hashlib.sha256(der.stdout).hexdigest() in ROOT_KEY_PINS:
            found.append(pem)
    return found


def make_pinned_ca():
    found = pinned_ca_text()
    if not found:
        raise Refused('none of the pinned SSL.com roots is in the system bundle - nothing could be checked')
    with open(PINNED_CA, 'w', encoding='ascii') as f:
        f.write('\n'.join(found) + '\n')
    os.chmod(PINNED_CA, 0o644)
    log(f'{PINNED_CA}: {len(found)} of {len(ROOT_KEY_PINS)} pinned roots found in {SYSTEM_CA}')


def osslsign_verify(args):
    return run(['osslsigncode', 'verify', '-CAfile', PINNED_CA, '-TSA-CAfile', SYSTEM_CA] + args, check=False, timeout=120)


def signer_has_registry_number(signed_file, kind):
    """kind 'pkcs7' for the catalog (DER PKCS#7); for a program the signer comes from osslsigncode's own report."""
    if kind == 'pkcs7':
        p = run(['openssl', 'pkcs7', '-inform', 'DER', '-in', signed_file, '-print_certs', '-noout'], check=False)
        text = p.stdout
    else:
        text = osslsign_verify(['-in', signed_file]).stdout
    return f'serialNumber = {REGISTRY_NUMBER}' in text or f'serialNumber={REGISTRY_NUMBER}' in text


def check_signature(release_dir, version):
    """The checks every PC makes before it installs (package_signature.cpp), as far as a Linux tool can make them:
    the signed list chains to a pinned root, its signer carries our registry number, it was signed for THIS version,
    every program in the package is in the list (its Authenticode hash) and every other file's hash is in it.
    Returns the sentence shown to the owner; raises Refused on the first failure."""
    if not os.path.exists(PINNED_CA):
        raise Refused(f'no pinned roots file ({PINNED_CA}) - run make-pinned-ca once')
    zip_path = os.path.join(release_dir, 'packages-v2', f'tagpulse-{version}.zip')
    if not os.path.isfile(zip_path):
        raise Refused(f'there is no package packages-v2/tagpulse-{version}.zip')
    with tempfile.TemporaryDirectory(prefix='rp-check-') as tmp:
        try:
            with zipfile.ZipFile(zip_path) as z:
                names = [n for n in z.namelist() if not n.endswith('/')]
                if 'tagpulse-package.cat' not in names:
                    raise Refused('the package carries no signed list of its files (tagpulse-package.cat)')
                z.extractall(tmp)
        except zipfile.BadZipFile as e:
            raise Refused(f'the package is not a readable zip ({e})') from e
        cat = os.path.join(tmp, 'tagpulse-package.cat')
        p = osslsign_verify(['-in', cat])
        if p.returncode != 0:
            raise Refused('the signed list is not signed under a pinned SSL.com root: ' + (p.stdout + p.stderr).strip()[-300:])
        if not signer_has_registry_number(cat, 'pkcs7'):
            raise Refused(f'the signed list is not signed by our company (registry number {REGISTRY_NUMBER})')
        cat_hex = open(cat, 'rb').read().hex()
        if (version.encode('utf-16-le') + b'\x00\x00').hex() not in cat_hex:
            raise Refused(f'the signed list was not signed for version {version}')
        checked = 0
        for name in names:
            if name == 'tagpulse-package.cat':
                continue
            path = os.path.join(tmp, name)
            with open(path, 'rb') as f:
                is_program = f.read(2) == b'MZ'
            if is_program:
                q = osslsign_verify(['-catalog', cat, '-in', path])
                if q.returncode != 0:
                    raise Refused(f'{name} is not in the signed list (or was changed)')
            else:
                data = open(path, 'rb').read()
                if hashlib.sha256(data).hexdigest() not in cat_hex and hashlib.sha1(data).hexdigest() not in cat_hex:
                    raise Refused(f'{name} is not in the signed list (or was changed)')
            checked += 1
    # The loose updater the service fetches when its own is missing (packages/updater-<ver>.exe): Authenticode itself.
    for name in sorted(os.listdir(os.path.join(release_dir, 'packages'))):
        if name.startswith('updater-') and name.endswith('.exe'):
            path = os.path.join(release_dir, 'packages', name)
            if osslsign_verify(['-in', path]).returncode != 0 or not signer_has_registry_number(path, 'program'):
                raise Refused(f'packages/{name} is not signed by our company under a pinned root')
    return f'{checked} file(s) match the list signed by AFOI KALOFORIDI OE ({REGISTRY_NUMBER}) for {version}'


# ------------------------------------------------------------------------------------------------------------ register
SAFE_PATH = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]*(?:/[A-Za-z0-9][A-Za-z0-9._-]*)*$')
HEX = {n: re.compile(f'^[0-9a-f]{{{n}}}$') for n in (32, 40, 64)}
STAGED_RE = re.compile(r'^r2://(?P<bucket>[a-z0-9-]+)/(?P<prefix>[a-z]+)/(?P<version>[0-9.]+b?)/(?P<upload>[0-9a-f]{32})'
                       r'/release\.json#sha256=(?P<sha>[0-9a-f]{64})$')


def check_list(meta, manifest_bytes):
    """The release's list (release.json, written by pre_release.bat) and its v2 list: a stable or beta version whose v2
    list names the same channel, one package that is the one its v2 list names, every file with its size and its three
    fingerprints, no setup installer. Checked on the Hetzner host before anything is ordered, and in the runner again
    against the files themselves (check_copy). Returns (version, manifest)."""
    version = meta.get('version', '') if isinstance(meta, dict) else ''
    if not isinstance(version, str) or not VERSION_RE.match(version):
        raise Refused(f"'{version}' is not a release version (digits, e.g. 0.7.34 - or 0.7.34b for a beta)")
    files = meta.get('files')
    if not isinstance(files, list) or not files:
        raise Refused('the release lists no files')
    listed = {}
    for f in files:
        rel = f.get('path') if isinstance(f, dict) else None
        if not isinstance(rel, str) or not SAFE_PATH.match(rel) or rel == 'release.json':
            raise Refused(f'{rel!r} is not a file name a release may carry')
        if rel in listed:
            raise Refused(f'{rel} is listed twice')
        if rel not in TOP_FILES and not re.match(r'^packages(-v2)?/[^/]+$', rel):
            raise Refused(f'{rel} is not part of a release')
        if not isinstance(f.get('size'), int) or f['size'] < 0 or not all(
                isinstance(f.get(k), str) and HEX[n].match(f[k]) for k, n in (('sha256', 64), ('git_blob', 40), ('md5', 32))):
            raise Refused(f'{rel}: its size or fingerprints are missing from the list')
        listed[rel] = f
    for rel in TOP_FILES:
        if rel not in listed:
            raise Refused(f'{rel} is missing from the release')
    if hashlib.sha256(manifest_bytes).hexdigest() != listed['manifest-v2.json']['sha256']:
        raise Refused('manifest-v2.json is not the one the release lists (SHA-256 differs)')
    try:
        manifest = json.loads(manifest_bytes.decode('utf-8-sig'))
    except ValueError as e:
        raise Refused(f'manifest-v2.json is not readable ({e})') from e
    zip_rel = f'packages-v2/tagpulse-{version}.zip'
    if manifest.get('version') != version or manifest.get('url') != zip_rel:
        raise Refused(f"manifest-v2.json names {manifest.get('version')} / {manifest.get('url')}, not {version} / {zip_rel}")
    # The channel the release was BUILT for (-BetaSuffix writes "beta") must be the one its version sends it to.
    if manifest.get('channel') != channel_of(version):
        raise Refused(f"manifest-v2.json was made for the {manifest.get('channel')!r} channel, but {version} is a "
                      f"{channel_of(version)} version")
    if [p for p in listed if p.startswith('packages-v2/')] != [zip_rel]:
        raise Refused(f'packages-v2 must hold exactly one package, {zip_rel}')
    if listed[zip_rel]['sha256'] != str(manifest.get('sha256', '')).lower():
        raise Refused('the package is not the one manifest-v2.json names (SHA-256 differs)')
    if any(p.startswith('packages/setup-') for p in listed):
        raise Refused('a setup installer is not part of a dashboard release - publish it with updater --setup')
    return version, manifest


def check_copy(incoming):
    """The copy the runner fetched from the waiting area: nothing more and nothing less than its list, every file whole
    (size and all three fingerprints), and a list that passes check_list. Returns (version, meta, manifest)."""
    meta = json.load(open(os.path.join(incoming, 'release.json'), encoding='utf-8-sig'))
    listed = {f['path']: f for f in meta.get('files', []) if isinstance(f, dict) and isinstance(f.get('path'), str)}
    present = set()
    for root, dirs, files in os.walk(incoming):
        for fn in files + dirs:
            if os.path.islink(os.path.join(root, fn)):
                raise Refused(f'{fn} is a link, not a file - refused')
        for fn in files:
            rel = os.path.relpath(os.path.join(root, fn), incoming).replace(os.sep, '/')
            if rel != 'release.json':
                present.add(rel)
    if present != set(listed):
        raise Refused(f'the waiting copy differs from its list: missing {sorted(set(listed) - present)}, '
                      f'extra {sorted(present - set(listed))}')
    for rel, f in listed.items():
        path = os.path.join(incoming, rel)
        if os.path.getsize(path) != f.get('size') or fingerprints_file(path) != (f.get('sha256'), f.get('git_blob'), f.get('md5')):
            raise Refused(f'{rel} did not arrive whole (size or fingerprints differ)')
    version, manifest = check_list(meta, open(os.path.join(incoming, 'manifest-v2.json'), 'rb').read())
    return version, meta, manifest


def staged_location(version, upload, release_sha):
    """Where a registered release waits (release_candidates.staged_dir): the waiting area, its upload and the SHA-256
    of its list - a send fetches exactly the list that was checked and registered, or refuses."""
    return f'r2://{WAIT_BUCKET}/{WAIT_PREFIX}/{version}/{upload}/release.json#sha256={release_sha}'


def parse_staged(cand):
    m = STAGED_RE.match(cand.get('staged_dir') or '')
    if not m or m['version'] != cand['version'] or m['bucket'] != WAIT_BUCKET or m['prefix'] != WAIT_PREFIX:
        raise Refused(f"{cand['version']} was prepared the old way (its files on the Hetzner host) - run pre_release.bat "
                      f"for it again, then send it")
    return m['upload'], m['sha']


def cmd_register(stdin_text):
    """pre_release.bat put the files in the waiting area and sends their LIST here (JSON on stdin: upload, and the exact
    bytes of release.json and manifest-v2.json, base64). The runner checks the files; this host registers the result."""
    try:
        data = json.loads(stdin_text.lstrip('﻿'))     # a Windows pipe may put a byte-order mark in front
        upload = data['upload']
        release_bytes = base64.b64decode(data['release_json_b64'], validate=True)
        manifest_bytes = base64.b64decode(data['manifest_json_b64'], validate=True)
        meta = json.loads(release_bytes.decode('utf-8-sig'))
    except (ValueError, KeyError, TypeError) as e:
        raise Refused(f'the release list did not arrive readable ({type(e).__name__})') from e
    if not isinstance(upload, str) or not HEX[32].match(upload):
        raise Refused('the release list names no upload of the waiting area')
    version, manifest = check_list(meta, manifest_bytes)
    release_sha = hashlib.sha256(release_bytes).hexdigest()
    log(f'register {version}: the runner checks upload {upload}')
    print(f'Checking {version} in the waiting area (GitHub runner) ...', flush=True)
    result = Runner(read_keys()).order('check', version, upload, release_sha, '', progress=True)
    if not result.get('ok'):
        # The copy could not be checked at all (incomplete, changed, unreadable): nothing is registered.
        raise Refused(str(result.get('says') or 'the runner could not check the release'))
    check_ok, says = bool(result.get('check_ok')), str(result.get('says', ''))[:2000]
    verdict = db_json(
        'SELECT private.release_job_register(' + ', '.join([
            sql_text(version), sql_text(staged_location(version, upload, release_sha)), sql_text(meta.get('notes', '')),
            sql_text(meta.get('prepared_by', '')), sql_text(meta.get('prepared_at')) + '::timestamptz',
            sql_text(json.dumps(manifest)) + '::jsonb', sql_text(json.dumps(meta['files'])) + '::jsonb',
            'true' if check_ok else 'false', sql_text(says)]) + ');')
    if 'replaced' not in verdict:
        # Refused by the database (already sent, or being sent now): what went out stays as it is.
        raise Refused(verdict.get('says', 'refused'))
    # Registered (a release that failed the check is registered too, so the pop-up shows WHY it cannot be sent). A
    # waiting release of the same version is replaced by this one.
    if not check_ok:
        raise Refused(f'registered as NOT usable: {says}')
    log(f'WAITING {version}: {says}')
    print(f'OK {version} is waiting in the private waiting area at Cloudflare - nothing was published. {says}')


# ---------------------------------------------------------------------------------------------- the runner (GitHub)
class WaitingArea:
    """WAIT_PREFIX/ in the feed's bucket, where the signing PC put the release (tools\\release_waiting.ps1, with the
    feed's own R2 key). Only the runner reads it; our download server serves feed/ only, so no PC can."""

    def __init__(self, keys):
        if not all(keys.get(k) for k in ('R2_ENDPOINT', 'R2_ACCESS_KEY_ID', 'R2_SECRET_ACCESS_KEY')):
            raise Refused('the runner has no key for the waiting area')
        self.s3 = S3Place(keys['R2_ENDPOINT'], WAIT_BUCKET, '', keys['R2_ACCESS_KEY_ID'],
                          keys['R2_SECRET_ACCESS_KEY'], keys.get('R2_REGION', 'auto'), '')

    def _get(self, key):
        code, _h, body = self.s3._request('GET', key)
        if code == 404:
            raise Refused(f'{key} is not in the waiting area')
        if code != 200:
            raise Refused(f'the waiting area could not be read ({key}): HTTP {code}')
        return body

    def fetch(self, version, upload, release_sha, dest):
        base = f'{WAIT_PREFIX}/{version}/{upload}/'
        release_bytes = self._get(base + 'release.json')
        if hashlib.sha256(release_bytes).hexdigest() != release_sha:
            raise Refused('the waiting copy is not the one that was registered (its list changed since)')
        try:
            meta = json.loads(release_bytes.decode('utf-8-sig'))
        except ValueError as e:
            raise Refused(f'the waiting copy\'s list is not readable ({e})') from e
        # Every name first, before anything is fetched or written.
        rels = [f.get('path') if isinstance(f, dict) else None for f in (meta.get('files', []) if isinstance(meta, dict) else [])]
        for rel in rels:
            if not isinstance(rel, str) or not SAFE_PATH.match(rel) or rel == 'release.json':
                raise Refused(f'{rel!r} is not a file name a release may carry')
        for rel in rels:
            path = os.path.join(dest, *rel.split('/'))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'wb') as out:
                out.write(self._get(base + rel))
        with open(os.path.join(dest, 'release.json'), 'wb') as out:
            out.write(release_bytes)

    def version_of_upload(self, upload):
        """The release a waiting copy holds, found by its upload (WAIT_PREFIX/<version>/<upload>/): exactly one version
        folder may hold it. A pull back names the copy of the release that comes back this way - release.yml carries
        one version only, the one that leaves the lists."""
        found = {k.split('/')[1] for k in self._keys(f'{WAIT_PREFIX}/')
                 if len(k.split('/')) >= 4 and k.split('/')[2] == upload}
        if not found:
            raise Refused(f'the waiting copy {upload} is no longer in the waiting area - that release cannot be sent again')
        if len(found) > 1 or not VERSION_RE.match(next(iter(found))):
            raise Refused(f'the waiting copy {upload} is not one release ({", ".join(sorted(found))})')
        return found.pop()

    def clear_sent(self, version, keep):
        """After `version` went out: every waiting copy of its channel BELOW it is removed - none of them can be sent any
        more (each place refuses a version that is not newer than the one it gives everyone) - except the copies of
        `keep`, the release the three places named before this send: a pull back (284) publishes it again. Its own copy
        stays until a newer one goes out: the Hetzner host's own read-back may still fail this send, and a repeated
        press needs it. Returns how many files went."""
        removed = 0
        for key in self._keys(f'{WAIT_PREFIX}/'):
            parts = key.split('/')
            if (len(parts) < 4 or not VERSION_RE.match(parts[1]) or channel_of(parts[1]) != channel_of(version)
                    or version_key(parts[1]) >= version_key(version) or parts[1] == keep):
                continue
            code, _h, _b = self.s3._request('DELETE', key)
            if code not in (200, 204, 404):
                raise Refused(f'{key} could not be removed: HTTP {code}')
            removed += 1
        return removed

    def remove_version(self, version):
        """A prepared release that was never sent (191): every file of `version` in the waiting area - each upload of it
        (pre_release run again makes a new one) - and then the folder listed again, which must be empty. Returns how
        many files went."""
        prefix = f'{WAIT_PREFIX}/{version}/'        # the slash: removing 0.7.36 must leave 0.7.36b alone
        removed = 0
        for key in self._keys(prefix):
            code, _h, _b = self.s3._request('DELETE', key)
            if code not in (200, 204, 404):
                raise Refused(f'{key} could not be removed: HTTP {code}')
            removed += 1
        left = self._keys(prefix)
        if left:
            raise Refused(f'{len(left)} file(s) of {version} are still in the waiting area after the removal')
        return removed

    def _keys(self, prefix):
        keys, token = [], None
        while True:
            q = {'list-type': '2', 'prefix': prefix}
            if token:
                q['continuation-token'] = token
            code, _h, body = self.s3._request('GET', '', query=q)
            if code != 200:
                raise Refused(f'the waiting area could not be listed: HTTP {code}')
            text = body.decode()
            keys += re.findall(r'<Key>([^<]+)</Key>', text)
            m = re.search(r'<NextContinuationToken>([^<]+)</NextContinuationToken>', text)
            if not m:
                return keys
            token = m.group(1)


def scrubbed(result, keys):
    """The answers branch is public (the feed repository is): no key, and not the feed's hidden folder name either, may
    stand in an answer - a failure message can carry a storage key or an address."""
    text = json.dumps(result)
    names = ('R2_PUBLIC_BASE', 'R2_FEED_PREFIX', 'R2_ENDPOINT', 'R2_ACCESS_KEY_ID', 'R2_SECRET_ACCESS_KEY',
             'CODEBERG_TOKEN', 'GITHUB_TOKEN')
    values = [(keys.get(n, ''), n) for n in names]
    values += [(part, 'R2_FEED_PREFIX') for part in keys.get('R2_FEED_PREFIX', '').split('/')]
    for value, name in values:
        if len(value) >= 8:
            text = text.replace(value, f'<{name}>')
    return json.loads(text)


class Progress:
    """How far this run is, put for the Hetzner host as results/<nonce>.progress - one file, replaced. It never holds up a
    release: a thread of its own writes it, only the latest state is written, and after TOLD_MISSES failures no more is
    tried. GitHub takes the writes to one branch only one after another, so close() - the work is over, the answer is not
    given yet - waits for the one on its way, at most its own limit."""

    def __init__(self, answers, nonce):
        self.steps = {}
        self._answers, self._nonce = answers, nonce
        self._lock, self._news, self._over = threading.Lock(), threading.Event(), False
        self._writer = threading.Thread(target=self._write, daemon=True)
        self._writer.start()

    def begin(self, step, state=None):
        self._set(step, state, False)

    def end(self, step, state=None):
        self._set(step, state, True)

    def _set(self, step, state, over):
        with self._lock:
            s = self.steps.setdefault(step, {'from': now_text()})
            if over:
                s['to'] = now_text()
            if state is not None:
                s['state'] = state
        self._news.set()

    def _write(self):
        sha, missed = None, 0
        while missed < TOLD_MISSES:
            self._news.wait()
            self._news.clear()
            with self._lock:
                if self._over:
                    return
                told = {'nonce': self._nonce, 'steps': {k: dict(v) for k, v in self.steps.items()}}
            try:
                sha = self._answers.put_latest(f'{self._nonce}.progress', told, sha)
            except Exception as e:      # whatever it is: a report that is lost is a line the window does not show
                missed += 1
                log(f'how far it is could not be told: {e}')

    def close(self):
        with self._lock:
            self._over = True
        self._news.set()
        self._writer.join(2 * TOLD_LIMIT_S + 2)     # to connect, and to be answered


def cmd_runner():
    """One order, in the GitHub Actions run (release.yml). Answers the Hetzner host on RESULTS_BRANCH: <nonce>.started
    once it begins, <nonce>.json at the end (also written to RESULT_FILE in the run)."""
    order, version, upload = (os.environ.get(n, '') for n in ('RP_ORDER', 'RP_VERSION', 'RP_UPLOAD'))
    release_sha, open_rollout, nonce = (os.environ.get(n, '') for n in ('RP_RELEASE_SHA', 'RP_OPEN_ROLLOUT', 'RP_NONCE'))
    start_by = os.environ.get('RP_START_BY', '')
    result = {'nonce': nonce, 'order': order, 'version': version, 'ok': False, 'check_ok': False, 'says': '',
              'places': {}}
    keys, answers, progress = {}, None, None
    try:
        # A remove names the version only (every upload of it goes); every other order names the copy it works on.
        copy_named = (HEX[32].match(upload) and HEX[64].match(release_sha)) if order != 'remove' else upload == release_sha == ''
        if (order not in ORDERS or not VERSION_RE.match(version) or not copy_named
                or not HEX[32].match(nonce) or not re.match(r'^[0-9]{10}$', start_by)
                or (open_rollout and not VERSION_RE.match(open_rollout))
                # 284: a pull back is for a stable release, with no release in steps open.
                or (order == 'pull_back' and (channel_of(version) != 'stable' or open_rollout))):
            raise Refused('the order is not one this runner carries out')
        keys = keys_from_env()
        answers = Answers(keys.get('GITHUB_TOKEN', ''))
        # The host cannot stop a run: it stops WAITING for one at start_by (and a little after). A run GitHub began
        # later than that must do nothing - the host has already told the owner nothing was done.
        if time.time() > int(start_by):
            raise Refused('GitHub began this run after the Hetzner host had stopped waiting for it - nothing was done')
        answers.put(f'{nonce}.started', {'nonce': nonce, 'order': order, 'version': version})
        progress = Progress(answers, nonce)
        if order == 'remove':
            progress.begin('remove')
            gone = WaitingArea(keys).remove_version(version)
            progress.end('remove', 'ok')
            result['ok'] = True
            result['says'] = f'{gone} file(s) of {version} removed from the waiting area at Cloudflare - none is left'
            return
        with tempfile.TemporaryDirectory(prefix='rp-release-') as d:
            area = WaitingArea(keys)
            # The release the copy holds: the order's version - for a pull back the release that comes back, found by
            # its upload, a stable release older than the one that leaves.
            send = version
            progress.begin('fetch')
            if order == 'pull_back':
                send = area.version_of_upload(upload)
                if channel_of(send) != 'stable' or version_key(send) >= version_key(version):
                    raise Refused(f'the waiting copy {upload} holds {send} - not a stable release before {version}')
                result['to_version'] = send
            area.fetch(send, upload, release_sha, d)
            got, _meta, _manifest = check_copy(d)
            if got != send:
                raise Refused(f'the waiting copy is {got}, not {send}')
            progress.end('fetch', 'ok')
            progress.begin('check')
            try:
                result['check_ok'], result['says'] = True, check_signature(d, send)
            except Refused as e:
                result['check_ok'], result['says'] = False, str(e)
            progress.end('check', 'ok' if result['check_ok'] else 'failed')
            if order == 'check':
                result['ok'] = True
                return
            if not result['check_ok']:
                raise Refused(f'{send} did not pass the signature check: {result["says"]}')
            # The order must fit the release's channel (189 refuses the others before they are queued, the Hetzner
            # host again before it orders; checked here as well, where the keys are).
            if (order == 'to_beta') != (channel_of(version) == 'beta'):
                raise Refused(f'{version} is a {channel_of(version)} release - "{order}" is not for it')
            places = places_from_keys(keys)
            missing = [n for n, p in places.items() if p is None]
            if missing:
                raise Refused('the runner has no key for: ' + ', '.join(missing))
            if not os.path.exists(PINNED_CA) or shutil.which('osslsigncode') is None:
                raise Refused('the runner has no signature checker')
            guard = pull_back_guard(version, send) if order == 'pull_back' else feed_guard(d, version, order, open_rollout)
            # Every place on its own (job 8, 2026-12-19; on 2026-12-18 Codeberg could not hand out its own copy and the
            # release then never reached our download server): a place that breaks down is marked failed and the next
            # one is still sent to. Only a place whose GUARD says no (NotForThisPlace) leaves the places after it as
            # they are. Pressing the button again repeats the request: a place that already holds the release says so
            # and is read back again.
            ok, said_no = True, ''
            for name in PLACES:
                if said_no:
                    result['places'][name] = {'state': 'not started',
                                              'says': f'not started because {said_no} said no to this request'}
                    progress.end(name, 'not started')
                    continue
                place = places[name]
                progress.begin(name, 'sending')
                try:
                    said = place.publish(d, send, order, guard)
                    result['places'][name] = {'state': 'uploaded', 'says': said}
                    progress.begin(name, 'reading')
                    said = f'{said}; {place.read_back()}'
                    result['places'][name] = {'state': 'ok', 'says': said}
                except NotForThisPlace as e:
                    ok, said_no = False, name
                    result['places'][name] = {'state': 'failed', 'says': str(e)}
                except Refused as e:
                    ok = False
                    result['places'][name] = {'state': 'failed', 'says': str(e)}
                except Exception as e:      # whatever broke at one place is that place's alone
                    ok = False
                    result['places'][name] = {'state': 'failed', 'says': f'{type(e).__name__}: {e}'}
                progress.end(name, result['places'][name]['state'])
            result['ok'] = ok
            result['says'] = 'all three places confirmed' if ok else 'not every place confirmed'
            if ok and order == 'pull_back':
                # Nothing is tidied: the copy of the release that leaves goes with the next release's tidy.
                result['says'] = f'all three places confirmed: they name {send} again, {version} is off them'
            if ok and order in ('to_everyone', 'to_beta'):
                # Tidying only: the release is out whatever this says, and the next release tries again. Said apart
                # ('tidy'): the Hetzner host adds it to what the pop-up shows.
                progress.begin('tidy')
                keep = guard.named_before()
                if keep is None:
                    result['tidy'] = ('the waiting copies stay until the next release (the three places did not all '
                                      'name one earlier release before this send)')
                else:
                    try:
                        gone = area.clear_sent(version, keep)
                        result['tidy'] = (f'{gone} waiting file(s) of {channel_of(version)} releases before {version} '
                                          f'removed - {keep} kept (a pull back would bring it back)')
                    except Refused as e:
                        result['tidy'] = f'the waiting copies stay until the next release ({e})'
                progress.end('tidy', 'ok')
                result['says'] += f'; {result["tidy"]}'
    except Refused as e:
        result['ok'], result['says'] = False, str(e)
    except Exception as e:      # whatever stopped it is reported to the dashboard, never lost
        result['ok'], result['says'] = False, f'{type(e).__name__}: {e}'
    finally:
        if progress is not None:
            progress.close()
            result['steps'] = progress.steps        # whole, also what was not told on the way
        result = scrubbed(result, keys)
        with open(RESULT_FILE, 'w', encoding='utf-8') as f:
            json.dump(result, f)
        if answers is not None:
            try:
                answers.put(f'{nonce}.json', result)
            except Refused as e:
                log(f'the answer could not be given to the Hetzner host: {e}')
        log(f'{order} {version}: {"OK" if result["ok"] else "NOT OK"} - {result["says"]}')


# ----------------------------------------------------------------------------- the answers (runner -> Hetzner host)
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect is not followed: Python would send our key along to wherever it points."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


NO_REDIRECT = urllib.request.build_opener(_NoRedirect)
POLL_S = float(os.environ.get('RP_POLL_S', '5'))
RUNNER_START_S = int(os.environ.get('RP_RUNNER_START_S', '600'))     # a run must begin within this (start_by)
START_GRACE_S = int(os.environ.get('RP_START_GRACE_S', '120'))       # its first answer may take this much longer
PUT_PAUSES_S = (1, 2, 4, 8, None)        # the answer is tried this often; None: that was the last try
READBACK_TRIES, READBACK_PAUSE_S = 3, float(os.environ.get('RP_READBACK_PAUSE_S', '15'))


class Answers:
    """results/<name> on RESULTS_BRANCH of the feed repository, through GitHub's contents API: the runner writes them with
    the run's own token, the Hetzner host reads them with its GITHUB_TOKEN (Contents: read). The branch has a history of
    its own (no commit of the feed), and no PC reads it."""

    def __init__(self, token, api=None, repo=None):
        self.token = token
        self.api = (api or GITHUB_API).rstrip('/')
        self.repo = repo or RUNNER_REPO

    def call(self, method, path, body=None, timeout=30):
        if not self.token:
            raise Refused('no GitHub key - the runner at GitHub cannot be reached')
        headers = {'Accept': 'application/vnd.github+json', 'Authorization': f'Bearer {self.token}',
                   'X-GitHub-Api-Version': '2022-11-28', 'User-Agent': 'tagpulse-release-publisher'}
        if body is not None:
            headers['Content-Type'] = 'application/json'
        req = urllib.request.Request(self.api + path, data=json.dumps(body).encode() if body is not None else None,
                                     method=method, headers=headers)
        try:
            with NO_REDIRECT.open(req, timeout=timeout) as r:
                data = r.read()
                if data and 'json' in (r.headers.get('Content-Type') or ''):
                    try:
                        data = json.loads(data)
                    except ValueError as e:
                        raise NoAnswer('GitHub\'s answer broke off on the way') from e
                return r.status, data
        except urllib.error.HTTPError as e:
            data = e.read()[:2000]
            try:
                data = json.loads(data)
            except ValueError:
                pass
            return e.code, data
        except (urllib.error.URLError, OSError, http.client.HTTPException) as e:
            raise NoAnswer(f'GitHub could not be reached: {getattr(e, "reason", e)}') from e

    def get(self, name, timeout=30):
        """The answer, or None while there is none (yet)."""
        try:
            code, data = self.call('GET', f'/repos/{self.repo}/contents/results/{name}?ref={RESULTS_BRANCH}', timeout=timeout)
        except NoAnswer:
            return None         # a passing hiccup of the line (job 10): the run at GitHub goes on, the caller keeps looking
        if code in (401, 403):
            raise Refused(f'GitHub refused the Hetzner host\'s key for {self.repo}: HTTP {code}')
        if code != 200 or not isinstance(data, dict):
            return None         # not there yet - or a passing hiccup: the caller keeps looking until its time is up
        try:
            return json.loads(base64.b64decode(data.get('content', '')).decode('utf-8'))
        except (ValueError, TypeError):
            return None

    def put(self, name, obj):
        """Runner side: one answer (a new file - its name carries the order's nonce). The Hetzner host waits for it, so it is
        tried again when GitHub is still busy with another write to the branch (409: Progress's last one was cut off here
        but goes on there) or could not be reached for a moment."""
        path = f'/repos/{self.repo}/contents/results/{name}'
        body = {'message': f'release runner: {name}', 'branch': RESULTS_BRANCH,
                'content': base64.b64encode(json.dumps(obj).encode('utf-8')).decode()}
        for pause in PUT_PAUSES_S:
            try:
                code, data = self.call('PUT', path, body)
            except NoAnswer:
                if pause is None:
                    raise
            else:
                if code != 409 or pause is None:
                    break
            time.sleep(pause)
        if code not in (200, 201) and not self._branch_exists():
            self._make_branch()             # the very first answer (or the branch was deleted)
            code, data = self.call('PUT', path, body)
        if code == 422:                     # written once already: replaced
            c2, d2 = self.call('GET', f'{path}?ref={RESULTS_BRANCH}')
            if c2 == 200 and isinstance(d2, dict) and d2.get('sha'):
                code, data = self.call('PUT', path, dict(body, sha=d2['sha']))
        if code not in (200, 201):
            raise Refused(f'the answer {name} could not be written at GitHub: HTTP {code} {str(data)[:200]}')

    def put_latest(self, name, obj, sha):
        """Runner side: a file that is replaced again and again (Progress). sha: what the call before returned, None for the
        first - GitHub replaces a file only when it is named by the fingerprint it has now. One try with a short limit."""
        body = {'message': f'release runner: {name}', 'branch': RESULTS_BRANCH,
                'content': base64.b64encode(json.dumps(obj).encode('utf-8')).decode()}
        if sha:
            body['sha'] = sha
        code, data = self.call('PUT', f'/repos/{self.repo}/contents/results/{name}', body, timeout=TOLD_LIMIT_S)
        content = data.get('content') if code in (200, 201) and isinstance(data, dict) else None
        if not isinstance(content, dict) or not content.get('sha'):
            raise Refused(f'HTTP {code}')
        return content['sha']

    def _branch_exists(self):
        return self.call('GET', f'/repos/{self.repo}/branches/{RESULTS_BRANCH}')[0] == 200

    def _make_branch(self):
        code, tree = self.call('POST', f'/repos/{self.repo}/git/trees', {'tree': [{
            'path': 'README.md', 'mode': '100644', 'type': 'blob',
            'content': 'Answers of the TagPulse release runner to its Hetzner host (results/). Not part of the update '
                       'feed: no PC reads this branch.\n'}]})
        if code == 201 and isinstance(tree, dict):
            code, commit = self.call('POST', f'/repos/{self.repo}/git/commits',
                                     {'message': 'release runner answers', 'tree': tree['sha'], 'parents': []})
            if code == 201 and isinstance(commit, dict):
                code, _d = self.call('POST', f'/repos/{self.repo}/git/refs',
                                     {'ref': f'refs/heads/{RESULTS_BRANCH}', 'sha': commit['sha']})
                if code in (201, 422):      # 422: another run made it a moment ago
                    return
        raise Refused(f'the branch {RESULTS_BRANCH} for the answers could not be made at GitHub: HTTP {code}')


# --------------------------------------------------------------------------------------- the Hetzner host's orders
class Runner:
    """Our runner at GitHub as the Hetzner host gives it orders: RUNNER_WORKFLOW in the feed repository, started by a
    repository_dispatch - GitHub asks Contents: write for it, the right the host's GITHUB_TOKEN has had all along. That
    key cannot change the workflow (GitHub asks the Workflows right for that) and never sees the run's secrets. It
    cannot stop a run either: a run checks the order's start_by itself, and GitHub ends one 25 minutes after it
    began (release.yml) - both inside RUNNER_WAIT_S."""

    def __init__(self, keys):
        self.answers = Answers(keys.get('GITHUB_TOKEN', ''), keys.get('RUNNER_API', GITHUB_API),
                               keys.get('RUNNER_REPO', RUNNER_REPO))

    def ready(self):
        """True when the workflow and the runner program are on the feed repository's main branch (the one a
        repository_dispatch runs from), read with the host's own key - a key GitHub refuses is not ready either - and
        GitHub could read the workflow: it lists it by its name: line, switched on. A file GitHub cannot read it lists
        by its path, and an order then starts no run (2026-10-29: GitHub mailed "No jobs were run")."""
        try:
            if not all(self.answers.call('GET', f'/repos/{self.answers.repo}/contents/{path}')[0] == 200
                       for path in (RUNNER_WORKFLOW, RUNNER_PROGRAM)):
                return False
            code, data = self.answers.call('GET', f'/repos/{self.answers.repo}/actions/workflows?per_page=100')
        except Refused:
            return False
        listed = [w for w in (data.get('workflows', []) if code == 200 and isinstance(data, dict) else [])
                  if w.get('path') == RUNNER_WORKFLOW]
        return bool(listed) and listed[0].get('name') == RUNNER_WORKFLOW_NAME and listed[0].get('state') == 'active'

    def order(self, order, version, upload, release_sha, open_rollout, progress=False, on_look=None):
        """on_look(began, told): called at every look while the run is not over - whether it began, and the runner's own
        report of how far it is (None: none yet, or a runner from before job 10)."""
        nonce = secrets.token_hex(16)
        payload = {'order': order, 'version': version, 'upload': upload, 'release_sha': release_sha,
                   'open_rollout': open_rollout, 'nonce': nonce, 'start_by': str(int(time.time()) + RUNNER_START_S)}
        code, data = self.answers.call('POST', f'/repos/{self.answers.repo}/dispatches',
                                       {'event_type': RUNNER_EVENT, 'client_payload': payload})
        if code != 204:
            raise Refused(f'GitHub did not take the order: HTTP {code} {str(data)[:200]}')
        started, began, shown = time.monotonic(), False, 0
        while True:
            waited = time.monotonic() - started
            result = self.answers.get(f'{nonce}.json')
            if result is not None:
                break
            began = began or self.answers.get(f'{nonce}.started') is not None
            if on_look is not None:
                on_look(began, self._told(nonce) if began else None)
            if not began and waited > RUNNER_START_S + START_GRACE_S:
                raise Refused(f'GitHub took the order but began no run within {RUNNER_START_S // 60} minutes - nothing '
                              f'was done (a run that begins later does nothing)')
            if waited > RUNNER_WAIT_S:
                raise Refused(f'the runner gave no answer for "{order}" {version} within {RUNNER_WAIT_S // 60} minutes '
                              f'(GitHub has ended the run by now) - press the button again to repeat it; a place that '
                              f'already holds it says so')
            if progress and waited >= shown + 15:
                shown += 15
                print(f'  ... the runner at GitHub is on it ({int(waited)} s)', flush=True)
            time.sleep(POLL_S)
        if result.get('nonce') != nonce or result.get('order') != order or result.get('version') != version:
            raise Refused('the runner answered for another order')
        return result

    def _told(self, nonce):
        try:
            return self.answers.get(f'{nonce}.progress', timeout=TOLD_LIMIT_S)
        except Refused:
            return None         # the look at the answer itself says so when the key is refused


def runner_steps(told):
    """The steps of a runner's report, as far as they are ones: known names, times and words - nothing else of it is used."""
    steps, out = told.get('steps') if isinstance(told, dict) else None, {}
    for name in RUNNER_STEPS:
        s = steps.get(name) if isinstance(steps, dict) else None
        if not isinstance(s, dict) or not TIME_RE.match(str(s.get('from'))):
            continue
        out[name] = {'from': s['from']}
        if TIME_RE.match(str(s.get('to'))):
            out[name]['to'] = s['to']
        if s.get('state') in STEP_STATES:
            out[name]['state'] = s['state']
    return out


class Look:
    """What the dashboard sees of a request while it is carried out (migration 307): a sign of life, and how far it is.
    Nothing here can stop a release: what cannot be written is left out, and the log says so once."""

    def __init__(self, rid):
        self.rid, self.steps, self.missed = rid, {}, False

    def begin(self, step):
        self.steps[step] = {'from': now_text()}
        self.tell()

    def end(self, step, state='ok'):
        self.steps[step] = dict(self.steps.get(step, {'from': now_text()}), to=now_text(), state=state)
        self.tell()

    def runner(self, began, told):
        """The runner at GitHub: once its first step began it was ready."""
        steps = runner_steps(told)
        ready = min((s['from'] for s in steps.values()), default=now_text() if began else None)
        if ready is not None and 'to' not in self.steps.get('runner', {}):
            self.steps['runner'] = dict(self.steps.get('runner', {'from': ready}), to=ready, state='ok')
        self.steps.update(steps)
        self.tell()

    def tell(self):
        try:
            db(f"SET statement_timeout = '4s'; "
               f'SELECT private.release_job_alive({self.rid}, {sql_text(json.dumps(self.steps))}::jsonb);', timeout=TOLD_LIMIT_S)
        except Exception as e:
            if not self.missed:
                log(f'request {self.rid}: how far it is could not be written: {e}')
            self.missed = True


def read_back_here(keys, cand, version, action, name):
    """The Hetzner host's OWN read-back of one place, by fingerprints only - it never holds the files: what the
    registered list says the place must serve now, against GitHub's / Codeberg's file list or our download server's
    answer to a HEAD (its ETag is the file's md5). The runner read every place back too; this one does not take its
    word for it. A place's file list can lag a push by seconds: READBACK_TRIES looks, READBACK_PAUSE_S apart."""
    for attempt in range(1, READBACK_TRIES + 1):
        try:
            return _read_back_once(keys, cand, version, action, name)
        except Refused:
            if attempt == READBACK_TRIES:
                raise
            time.sleep(READBACK_PAUSE_S)


def _read_back_once(keys, cand, version, action, name):
    ch = channel_of(version)
    files = {f['path']: f for f in cand['files']}
    zip_rel = f'packages-v2/tagpulse-{version}.zip'
    if action == 'send_in_steps':
        want = {zip_rel: files[zip_rel], ROLLOUT_FILE: files['manifest-v2.json']}
    else:
        top = TOP_FILES if name == 'github' else [t for t in TOP_FILES if t != 'updater_versions.md']
        want = {t: files[t] for t in top}
        want[zip_rel] = files[zip_rel]
        if name in ('github', 'r2'):
            want.update({rel: f for rel, f in files.items() if rel.startswith('packages/')})
        if action in WHOLE_LISTS:
            want[ROLLOUT_FILE] = None
    bad = []
    if name in ('github', 'codeberg'):
        repo = keys.get(f'{name.upper()}_REPO', 'gkal/tagpulse-updates')
        api = 'https://api.github.com' if name == 'github' else 'https://codeberg.org/api/v1'
        remote = keys.get(f'{name.upper()}_REMOTE', '')   # file:// in the tests only; else the public API
        place = GitPlace(name, remote, keys.get(f'{name.upper()}_BRANCH', 'main'), False, api, '', repo, False)
        tree = place.remote_tree()
        for rel, f in want.items():
            got = tree.get(f'{ch}/{rel}')
            if f is None and got is not None:
                bad.append(f'{rel} (still there)')
            elif f is not None and got != f['git_blob']:
                bad.append(f'{rel} ({"missing" if got is None else "different"})')
        if action != 'send_in_steps':
            # Nothing else in the folders a full release replaces whole (Codeberg keeps no packages/ folder).
            for sub in ('packages-v2/',) + (('packages/',) if name == 'github' else ()):
                extra = [p for p in tree if p.startswith(f'{ch}/{sub}') and p[len(ch) + 1:] not in want]
                bad += [f'{p[len(ch) + 1:]} (left over)' for p in extra]
    else:
        base = keys.get('R2_PUBLIC_BASE', '').rstrip('/')
        if not base:
            raise Refused('r2: the Hetzner host has no R2_PUBLIC_BASE - it cannot read the download server back')
        for rel, f in want.items():
            req = urllib.request.Request(f'{base}/{ch}/{rel}', method='HEAD',
                                         headers={'User-Agent': 'tagpulse-release-publisher', 'Cache-Control': 'no-cache'})
            try:
                with urllib.request.urlopen(req, timeout=60) as r:
                    code, etag = r.status, (r.headers.get('ETag') or '').strip('"')
            except urllib.error.HTTPError as e:
                code, etag = e.code, ''
            except (urllib.error.URLError, OSError) as e:
                raise Refused(f'r2: our download server did not answer the Hetzner host ({getattr(e, "reason", e)})') from e
            if f is None and code != 404:
                bad.append(f'{rel} (still there)')
            elif f is not None and (code not in (200, 206) or etag != f['md5']):
                bad.append(f'{rel} ({"missing" if code == 404 else "different" if code in (200, 206) else f"HTTP {code}"})')
    if bad:
        raise Refused(f'{name} read back from the Hetzner host differently: ' + ', '.join(bad[:6]))
    return f'{name}: {len(want)} file(s) read back from the Hetzner host by fingerprint'


# ------------------------------------------------------------------------------------------------------- the 3 places
class GitPlace:
    """GitHub (normal history, published from a working copy) or Codeberg (history collapsed to one commit - see
    prepare_update_feed.ps1 - and, job 8, published from its file list alone: _publish_by_list)."""
    # A copy that holds the place's file list only asks for no file contents - and no step may fetch one unasked.
    NO_FETCH = {'GIT_NO_LAZY_FETCH': '1'}

    def __init__(self, name, remote, branch, collapse, api, api_token, repo, copy_v1_and_notes):
        self.name, self.remote, self.branch, self.collapse = name, remote, branch, collapse
        self.api, self.api_token, self.repo, self.copy_v1_and_notes = api, api_token, repo, copy_v1_and_notes
        self.secret = None
        m = re.match(r'https://[^:]+:([^@]+)@', remote)
        if m:
            self.secret = m.group(1)
        self.expected = {}       # path -> git blob sha (or None = must be absent), for the read-back

    def _git(self, args, cwd, env=None, text_in=None):
        return run(['git'] + args, cwd=cwd, secret=self.secret, env=env, text_in=text_in)

    def publish(self, release_dir, version, action, previous_feed_version_check):
        if self.collapse:
            return self._publish_by_list(release_dir, version, action, previous_feed_version_check)
        channel = channel_of(version)
        with tempfile.TemporaryDirectory(prefix=f'rp-{self.name}-') as tmp:
            run(['git', 'clone', '-q', '--depth', '1', '--branch', self.branch, self.remote, tmp], secret=self.secret)
            ch = os.path.join(tmp, channel)
            os.makedirs(os.path.join(ch, 'packages-v2'), exist_ok=True)
            previous_feed_version_check(self.name, ch)
            zip_name = f'tagpulse-{version}.zip'
            if action == 'send_in_steps':
                shutil.copyfile(os.path.join(release_dir, 'packages-v2', zip_name), os.path.join(ch, 'packages-v2', zip_name))
                shutil.copyfile(os.path.join(release_dir, 'manifest-v2.json'), os.path.join(ch, ROLLOUT_FILE))
                msg = f'release in steps v{version}'
            else:
                top = list(TOP_FILES) if self.copy_v1_and_notes else [f for f in TOP_FILES if f != 'updater_versions.md']
                for f in top:
                    shutil.copyfile(os.path.join(release_dir, f), os.path.join(ch, f))
                for old in os.listdir(os.path.join(ch, 'packages-v2')):
                    os.remove(os.path.join(ch, 'packages-v2', old))
                shutil.copyfile(os.path.join(release_dir, 'packages-v2', zip_name), os.path.join(ch, 'packages-v2', zip_name))
                if self.copy_v1_and_notes:
                    v1 = os.path.join(ch, 'packages')
                    os.makedirs(v1, exist_ok=True)
                    for old in os.listdir(v1):
                        os.remove(os.path.join(v1, old))
                    for f in os.listdir(os.path.join(release_dir, 'packages')):
                        shutil.copyfile(os.path.join(release_dir, 'packages', f), os.path.join(v1, f))
                if action in WHOLE_LISTS and os.path.exists(os.path.join(ch, ROLLOUT_FILE)):
                    os.remove(os.path.join(ch, ROLLOUT_FILE))
                msg = f'release v{version}'
            status = self._git(['status', '--porcelain'], tmp).stdout.strip()
            if not status:
                said = f'{self.name} already holds it'
            else:
                commit = ['-c', 'user.email=ci@tagpulse.local', '-c', 'user.name=TagPulse CI', 'commit', '-q', '-m', msg]
                self._git(['add', '-A'], tmp)
                self._git(commit, tmp)
                self._git(['push', '-q', 'origin', self.branch], tmp)
                said = f'{self.name}: {msg} pushed'
            # What this place must hold now: every file of the channel exactly as committed (git blob), and the
            # rollout file gone once the release went to everyone (or a pull back put the one before back).
            self.expected = {}
            for line in self._git(['ls-tree', '-r', 'HEAD', '--', channel], tmp).stdout.splitlines():
                meta, rel = line.split('	', 1)
                self.expected[rel] = meta.split()[2]
            if action in WHOLE_LISTS:
                self.expected[f'{channel}/{ROLLOUT_FILE}'] = None
            return said

    def _publish_by_list(self, release_dir, version, action, previous_feed_version_check):
        """The publish for a place whose history is collapsed to one commit (Codeberg), made from the place's FILE LIST
        alone (job 8, 2026-12-19). Until then the whole branch was copied first - the packages of both channels, 100 MB -
        only to add one package, and on 2026-12-18 Codeberg could not hand that copy out ("aborting due to possible
        repository corruption on the remote side"): the release reached neither Codeberg nor our download server.
        Here the place is asked for its file list and for the two small files the guard reads. The new commit is put
        together from the list: a file that stays is named by its fingerprint and never downloaded, only the new files
        travel. The outcome is the same single commit as before (Docs/60-Updates/
        PUBLISH_PLACES_CODEBERG_FAILURE_2026-12-18.md). A place that does not know such a copy gives a whole one."""
        channel = channel_of(version)
        zip_name = f'tagpulse-{version}.zip'
        with tempfile.TemporaryDirectory(prefix=f'rp-{self.name}-') as tmp, \
                tempfile.TemporaryDirectory(prefix=f'rp-{self.name}-now-') as now:
            # proactiveAuth: signed in from the first request (job 12; needs git 2.46, an older one leaves it out). It is written
            # into this copy's own settings, so whatever it asks the place for later goes signed in too.
            run(['git', 'clone', '-q', '-c', 'http.proactiveAuth=basic', '--depth', '1', '--filter=blob:none', '--no-checkout',
                 '--branch', self.branch, self.remote, tmp], secret=self.secret)
            listed = {}         # path -> (mode, kind, fingerprint): every file of the branch as the place holds it
            for entry in self._git(['ls-tree', '-r', '-z', 'HEAD'], tmp, self.NO_FETCH).stdout.split('\0'):
                if entry:
                    meta, path = entry.split('\t', 1)
                    listed[path] = tuple(meta.split())
            # What the guard reads of the place - its list and its file of a release in steps - each fetched alone.
            for f in ('manifest-v2.json', ROLLOUT_FILE):
                if f'{channel}/{f}' in listed:
                    self._file_to(tmp, listed[f'{channel}/{f}'][2], os.path.join(now, f))
            previous_feed_version_check(self.name, now)
            put = {}            # path -> the release's file that goes there
            if action == 'send_in_steps':
                put[f'{channel}/packages-v2/{zip_name}'] = os.path.join(release_dir, 'packages-v2', zip_name)
                put[f'{channel}/{ROLLOUT_FILE}'] = os.path.join(release_dir, 'manifest-v2.json')
                msg = f'release in steps v{version}'
            else:
                for f in (TOP_FILES if self.copy_v1_and_notes else [f for f in TOP_FILES if f != 'updater_versions.md']):
                    put[f'{channel}/{f}'] = os.path.join(release_dir, f)
                gone = [p for p in listed if p.startswith(f'{channel}/packages-v2/')]
                put[f'{channel}/packages-v2/{zip_name}'] = os.path.join(release_dir, 'packages-v2', zip_name)
                if self.copy_v1_and_notes:
                    gone += [p for p in listed if p.startswith(f'{channel}/packages/')]
                    for f in os.listdir(os.path.join(release_dir, 'packages')):
                        put[f'{channel}/packages/{f}'] = os.path.join(release_dir, 'packages', f)
                if action in WHOLE_LISTS:
                    gone.append(f'{channel}/{ROLLOUT_FILE}')
                for path in gone:
                    listed.pop(path, None)
                msg = f'release v{version}'
            for path, src in put.items():
                # The file's bytes as they are (no line-end rewriting): its fingerprint is the one the release's list
                # carries, the one both read-backs compare.
                sha = self._git(['hash-object', '-w', '--no-filters', '--', src], tmp, self.NO_FETCH).stdout.strip()
                listed[path] = ('100644', 'blob', sha)
            self._git(['read-tree', '--empty'], tmp, self.NO_FETCH)
            self._git(['update-index', '-z', '--index-info'], tmp, self.NO_FETCH,
                      ''.join(f'{mode} {kind} {sha}\t{path}\0' for path, (mode, kind, sha) in sorted(listed.items())))
            # --missing-ok: the files that stay are at the place, not in this copy.
            tree = self._git(['write-tree', '--missing-ok'], tmp, self.NO_FETCH).stdout.strip()
            if tree == self._git(['rev-parse', 'HEAD^{tree}'], tmp, self.NO_FETCH).stdout.strip():
                tip, said = 'HEAD', f'{self.name} already holds it'
            else:
                # Two pushes, and neither may need a file this copy does not hold (the first try, one push of a commit
                # with no parent, did: git wanted the place's old lists to compare the new ones with - "could not fetch
                # ... from promisor remote" - or, sent whole, every file of the branch).
                # 1. The new files, on a commit that follows the place's own: git leaves out everything that commit
                #    holds.
                # 2. The same files again as ONE commit with no parent - what Codeberg keeps, so that a deleted
                #    package's bytes do not stay in its history. The place holds every file by now: only the commit
                #    itself travels. Should this push fail, the place still serves the release; the next publish
                #    collapses the history again.
                # Both with pack.window=0 (job 9): git compares no file with another. Over https - the real places -
                # git sends every push "thin", each new file compared with the old file at the same place, and this
                # copy does not hold the old files: --no-thin is not handed on to git's https helper (the owner's first
                # press of job 8, 2026-12-19 12:33: "could not fetch ... from promisor remote"; the test then reached
                # its places as local folders, where --no-thin works). With no comparing git reads only the new files,
                # over any connection; they are one zip and a few small files, so nothing is lost by it.
                who = ['-c', 'user.email=ci@tagpulse.local', '-c', 'user.name=TagPulse CI']
                push = ['-c', 'pack.window=0', 'push', '-q']
                step = self._git(who + ['commit-tree', tree, '-p', 'HEAD', '-m', msg], tmp, self.NO_FETCH).stdout.strip()
                self._git(push + ['origin', f'{step}:refs/heads/{self.branch}'], tmp, self.NO_FETCH)
                tip = self._git(who + ['commit-tree', tree, '-m', msg], tmp, self.NO_FETCH).stdout.strip()
                self._git(push + ['--force', 'origin', f'{tip}:refs/heads/{self.branch}'], tmp, self.NO_FETCH)
                said = f'{self.name}: {msg} pushed'
            self.expected = {}
            for line in self._git(['ls-tree', '-r', tip, '--', channel], tmp, self.NO_FETCH).stdout.splitlines():
                meta, rel = line.split('\t', 1)
                self.expected[rel] = meta.split()[2]
            if action in WHOLE_LISTS:
                self.expected[f'{channel}/{ROLLOUT_FILE}'] = None
            return said

    def _file_to(self, cwd, sha, path):
        """One small file of the place, asked for by its fingerprint and written as it is."""
        with open(path, 'wb') as f:
            p = subprocess.run(['git', 'cat-file', 'blob', sha], cwd=cwd, stdout=f, stderr=subprocess.PIPE, timeout=900)
        if p.returncode != 0:
            text = p.stderr.decode('utf-8', 'replace').strip()
            if self.secret:
                text = text.replace(self.secret, '<key>')
            raise Refused(f'git failed: {text[-400:]}')

    def read_back(self):
        """Every expected file, as the place serves it now: the same git blob (or absent). One file list of the branch
        as the service holds it - no file is downloaded again."""
        tree = self.remote_tree()
        bad = []
        for rel, want in self.expected.items():
            got = tree.get(rel)
            if got != want:
                bad.append(f'{rel} ({"missing" if got is None else "different"})' if want else f'{rel} (still there)')
        if bad:
            raise Refused(f'{self.name} read back differently: ' + ', '.join(bad[:6]))
        return f'{self.name}: {len(self.expected)} file(s) read back exactly'

    def remote_tree(self):
        """{path: git blob sha} of every file on the branch, as the service answers now."""
        if self.remote.startswith('file://'):        # tests: a local bare repository stands in for the service
            out = run(['git', '--git-dir', self.remote[len('file://'):], 'ls-tree', '-r', self.branch]).stdout
            return {line.split('	', 1)[1]: line.split()[2] for line in out.splitlines()}
        branch = self._api(f'/repos/{self.repo}/branches/{urllib.parse.quote(self.branch)}')
        commit = branch.get('commit', {})
        sha = commit.get('sha') or commit.get('id')         # GitHub says sha, Codeberg (Forgejo) says id
        if not sha:
            raise Refused(f'{self.name} did not say which commit {self.branch} is')
        tree = self._api(f'/repos/{self.repo}/git/trees/{sha}?recursive=1&per_page=10000')
        if tree.get('truncated'):
            raise Refused(f'{self.name} answered with a shortened file list - it cannot be read back whole')
        return {e['path']: e['sha'] for e in tree.get('tree', []) if e.get('type') == 'blob'}

    def _api(self, path):
        headers = {'Accept': 'application/json', 'User-Agent': 'tagpulse-release-publisher'}
        if self.api_token:
            headers['Authorization'] = f'token {self.api_token}'
        try:
            with urllib.request.urlopen(urllib.request.Request(self.api + path, headers=headers), timeout=60) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            raise Refused(f'{self.name} could not be read back: HTTP {e.code}')
        except urllib.error.URLError as e:
            raise Refused(f'{self.name} could not be read back: {e.reason}')


class S3Place:
    """Our download server's storage (Cloudflare R2), through the S3 API with AWS Signature V4."""

    def __init__(self, endpoint, bucket, prefix, key_id, secret, region, public_base):
        self.name = 'r2'
        self.endpoint, self.bucket, self.prefix = endpoint.rstrip('/'), bucket, prefix.strip('/')
        self.key_id, self.secret, self.region = key_id, secret, region
        self.public_base = public_base.rstrip('/')
        self.channel = 'stable'  # the feed folder of the release being published (set by publish)
        self.expected = {}       # key -> md5 hex (or None = must be absent)
        self.public = {}         # public address -> sha256 hex (or None = must answer 404)

    def _request(self, method, key='', body=b'', query=None, content_type=None):
        host = urllib.parse.urlparse(self.endpoint).netloc
        path = '/' + self.bucket + ('/' + urllib.parse.quote(key) if key else '')
        qs = '&'.join(f'{urllib.parse.quote(k, safe="")}={urllib.parse.quote(v, safe="")}' for k, v in sorted((query or {}).items()))
        now = datetime.datetime.now(datetime.timezone.utc)
        amz_date, date = now.strftime('%Y%m%dT%H%M%SZ'), now.strftime('%Y%m%d')
        payload_hash = hashlib.sha256(body).hexdigest()
        headers = {'host': host, 'x-amz-content-sha256': payload_hash, 'x-amz-date': amz_date}
        if content_type:
            headers['content-type'] = content_type
        signed = ';'.join(sorted(headers))
        canonical = '\n'.join([method, path, qs, ''.join(f'{k}:{headers[k]}\n' for k in sorted(headers)), signed, payload_hash])
        scope = f'{date}/{self.region}/s3/aws4_request'
        to_sign = '\n'.join(['AWS4-HMAC-SHA256', amz_date, scope, hashlib.sha256(canonical.encode()).hexdigest()])
        k = ('AWS4' + self.secret).encode()
        for part in (date, self.region, 's3', 'aws4_request'):
            k = hmac.new(k, part.encode(), hashlib.sha256).digest()
        sig = hmac.new(k, to_sign.encode(), hashlib.sha256).hexdigest()
        headers['Authorization'] = f'AWS4-HMAC-SHA256 Credential={self.key_id}/{scope}, SignedHeaders={signed}, Signature={sig}'
        req = urllib.request.Request(self.endpoint + path + (('?' + qs) if qs else ''), data=body if method == 'PUT' else None,
                                     method=method, headers={k: v for k, v in headers.items() if k != 'host'})
        try:
            with urllib.request.urlopen(req, timeout=600) as r:
                return r.status, dict(r.headers), r.read()
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), e.read()

    def _key(self, rel):
        return f'{self.prefix}/{self.channel}/{rel}'

    def _put(self, rel, path, content_type):
        data = open(path, 'rb').read()
        code, _h, body = self._request('PUT', self._key(rel), data, content_type=content_type)
        if code != 200:
            raise Refused(f'r2 upload of {rel} failed: HTTP {code} {body[:200]!r}')
        self.expected[self._key(rel)] = hashlib.md5(data).hexdigest()

    def _delete(self, rel_key):
        code, _h, body = self._request('DELETE', rel_key)
        if code not in (200, 204, 404):
            raise Refused(f'r2 removal of {rel_key} failed: HTTP {code}')
        self.expected[rel_key] = None

    def _list(self, sub):
        keys, token = [], None
        while True:
            q = {'list-type': '2', 'prefix': self._key(sub)}
            if token:
                q['continuation-token'] = token
            code, _h, body = self._request('GET', '', query=q)
            if code != 200:
                raise Refused(f'r2 listing failed: HTTP {code}')
            text = body.decode()
            keys += re.findall(r'<Key>([^<]+)</Key>', text)
            m = re.search(r'<NextContinuationToken>([^<]+)</NextContinuationToken>', text)
            if not m:
                return keys
            token = m.group(1)

    def _get(self, rel, dest):
        code, _h, body = self._request('GET', self._key(rel))
        if code == 200:
            with open(dest, 'wb') as f:
                f.write(body)
        elif code != 404:
            raise Refused(f'r2 could not be read ({rel}): HTTP {code}')

    def publish(self, release_dir, version, action, previous_feed_version_check):
        self.expected, self.public = {}, {}
        self.channel = channel_of(version)
        with tempfile.TemporaryDirectory(prefix='rp-r2-') as tmp:
            self._get('manifest-v2.json', os.path.join(tmp, 'manifest-v2.json'))
            self._get(ROLLOUT_FILE, os.path.join(tmp, ROLLOUT_FILE))
            previous_feed_version_check(self.name, tmp)
        zip_name = f'tagpulse-{version}.zip'
        zip_path = os.path.join(release_dir, 'packages-v2', zip_name)
        if action == 'send_in_steps':
            self._put(f'packages-v2/{zip_name}', zip_path, 'application/zip')
            self._put(ROLLOUT_FILE, os.path.join(release_dir, 'manifest-v2.json'), 'application/json')
            self._public_check(ROLLOUT_FILE, os.path.join(release_dir, 'manifest-v2.json'))
            return f'r2: {zip_name} and {ROLLOUT_FILE} uploaded'
        self._put(f'packages-v2/{zip_name}', zip_path, 'application/zip')
        wanted = {self._key(f'packages-v2/{zip_name}')}
        for f in sorted(os.listdir(os.path.join(release_dir, 'packages'))):
            ct = 'application/zip' if f.endswith('.zip') else 'application/octet-stream'
            self._put(f'packages/{f}', os.path.join(release_dir, 'packages', f), ct)
            wanted.add(self._key(f'packages/{f}'))
        # The lists last: a PC that reads a new list finds every package it names already there.
        self._put('manifest.pb', os.path.join(release_dir, 'manifest.pb'), 'application/octet-stream')
        self._put('manifest.textproto', os.path.join(release_dir, 'manifest.textproto'), 'text/plain')
        self._put('manifest-v2.json', os.path.join(release_dir, 'manifest-v2.json'), 'application/json')
        self._public_check('manifest-v2.json', os.path.join(release_dir, 'manifest-v2.json'))
        if action in WHOLE_LISTS:
            self._delete(self._key(ROLLOUT_FILE))
            self._public_check(ROLLOUT_FILE, None)
        removed = 0
        for sub in ('packages-v2/', 'packages/'):
            for k in self._list(sub):
                # setup-*.exe is never published here (as prepare_update_feed.ps1) and so never removed either.
                if k not in wanted and not os.path.basename(k).startswith('setup-'):
                    self._delete(k)
                    removed += 1
        return f'r2: release v{version} uploaded, {removed} old package(s) removed'

    def _public_check(self, rel, local_path):
        """Read back what a PC reads: the public address in front of the storage (dl.tagpulse.ai/feed/...)."""
        if self.public_base:
            self.public[f'{self.public_base}/{self.channel}/{rel}'] = sha256_file(local_path) if local_path else None

    def read_back(self):
        bad = []
        for key, want in self.expected.items():
            code, headers, _b = self._request('HEAD', key)
            etag = (headers.get('ETag') or headers.get('etag') or '').strip('"')
            if want is None and code != 404:
                bad.append(f'{key} (still there)')
            elif want is not None and (code != 200 or etag != want):
                bad.append(f'{key} ({"missing" if code == 404 else "different"})')
        for url, want in self.public.items():
            try:
                with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'tagpulse-release-publisher',
                                                                                 'Cache-Control': 'no-cache'}), timeout=60) as r:
                    got = hashlib.sha256(r.read()).hexdigest()
            except urllib.error.HTTPError as e:
                got = None if e.code == 404 else f'HTTP {e.code}'
            except urllib.error.URLError as e:
                got = f'unreachable ({e.reason})'
            if got != want:
                bad.append(f'{url} as a PC reads it ({"missing" if got is None else "still there" if want is None else got if got.startswith(("HTTP", "unreachable")) else "different"})')
        if bad:
            raise Refused('r2 read back differently: ' + ', '.join(b.replace(self.prefix + '/', '') for b in bad[:6]))
        return f'r2: {len(self.expected)} file(s) read back exactly' + (
            f', {len(self.public)} as a PC reads them' if self.public else '')


def codeberg_remote(keys):
    """Codeberg's address as git takes it, with our key in it. (CODEBERG_REMOTE: the stand-in of the tests.)"""
    return keys.get('CODEBERG_REMOTE') or (
        f'https://gkal:{keys["CODEBERG_TOKEN"]}@codeberg.org/{keys.get("CODEBERG_REPO", "gkal/tagpulse-updates")}.git')


def places_from_keys(keys):
    """The three places, from the keys file. A place whose keys are missing is None (the pop-up shows it not ready)."""
    gh = cb = r2 = None
    if keys.get('GITHUB_TOKEN') or keys.get('GITHUB_REMOTE', '').startswith('file://'):
        repo = keys.get('GITHUB_REPO', 'gkal/tagpulse-updates')
        remote = keys.get('GITHUB_REMOTE') or f'https://x-access-token:{keys["GITHUB_TOKEN"]}@github.com/{repo}.git'
        gh = GitPlace('github', remote, keys.get('GITHUB_BRANCH', 'main'), False, 'https://api.github.com',
                      keys.get('GITHUB_TOKEN', ''), repo, True)
    if keys.get('CODEBERG_TOKEN') or keys.get('CODEBERG_REMOTE', '').startswith('file://'):
        repo = keys.get('CODEBERG_REPO', 'gkal/tagpulse-updates')
        cb = GitPlace('codeberg', codeberg_remote(keys), keys.get('CODEBERG_BRANCH', 'main'), True,
                      'https://codeberg.org/api/v1', keys.get('CODEBERG_TOKEN', ''), repo, False)
    if all(keys.get(k) for k in ('R2_ENDPOINT', 'R2_BUCKET', 'R2_FEED_PREFIX', 'R2_ACCESS_KEY_ID', 'R2_SECRET_ACCESS_KEY')):
        r2 = S3Place(keys['R2_ENDPOINT'], keys['R2_BUCKET'], keys['R2_FEED_PREFIX'], keys['R2_ACCESS_KEY_ID'],
                     keys['R2_SECRET_ACCESS_KEY'], keys.get('R2_REGION', 'auto'), keys.get('R2_PUBLIC_BASE', ''))
    return {'github': gh, 'codeberg': cb, 'r2': r2}


# ---------------------------------------------------------------------------------------------------------------- run
def mail(subject, text):
    if not MAIL_ON:
        log(f'mail (off): {subject}')
        return
    key = ''
    if os.path.exists(MAIL_ENV):
        for line in open(MAIL_ENV, encoding='utf-8'):
            if line.startswith('RESEND_API_KEY='):
                key = line.split('=', 1)[1].strip().strip('"')
    if not key:
        log('mail: no RESEND_API_KEY - not sent')
        return
    body = json.dumps({'from': MAIL_FROM, 'to': [MAIL_TO], 'subject': subject, 'text': text}).encode()
    # Named like the job's other web calls: sent with Python's own name, the mail service's front door answered 403
    # "error code: 1010" to every e-mail (2026-10-29, the first live presses).
    req = urllib.request.Request(MAIL_API, data=body, method='POST',
                                 headers={'Authorization': f'Bearer {key}', 'Content-Type': 'application/json',
                                          'User-Agent': 'tagpulse-release-publisher'})
    try:
        urllib.request.urlopen(req, timeout=20).read()
    except urllib.error.HTTPError as e:   # the service's own words say why (they never hold the key)
        log(f'mail failed: HTTP {e.code}: {" ".join(e.read()[:300].decode("utf-8", "replace").split())}')
    except Exception as e:          # a lost e-mail must never stop a release - it is logged
        log(f'mail failed: {e}')


def feed_guard(release_dir, version, action, open_rollout):
    """What each place holds now must allow this request: the version everyone gets is older (or, for a repeated
    'give to everyone', this same one), and a release in steps of this version, if one is there, is this package.
    A release file of ANOTHER version is replaced only when that version's steps are over (open_rollout = the version
    of the release in steps that is still open, '' for none): a withdrawn release leaves its file behind, harmless to
    the PCs (no step lets them in) - the next release's file takes its place."""
    ours = json.load(open(os.path.join(release_dir, 'manifest-v2.json'), encoding='utf-8-sig')).get('sha256')
    before = {}     # place -> the release its list named before this send ('' = no list)

    def check(place_name, channel_dir):
        mf = os.path.join(channel_dir, 'manifest-v2.json')
        current = ''
        if os.path.exists(mf):
            current = json.load(open(mf, encoding='utf-8-sig')).get('version', '')
            if current and version_key(current) >= version_key(version) and not (action in ('to_everyone', 'to_beta')
                                                                                  and current == version):
                raise NotForThisPlace(f'{place_name} already gives everyone {current} - {version} is not newer')
        before[place_name] = current
        rf = os.path.join(channel_dir, ROLLOUT_FILE)
        if os.path.exists(rf):
            other = json.load(open(rf, encoding='utf-8-sig'))
            if other.get('version') == version and other.get('sha256') != ours:
                raise NotForThisPlace(f'{place_name} already carries {version} in steps with ANOTHER package')
            if action == 'send_in_steps' and other.get('version') != version and other.get('version') == open_rollout:
                raise NotForThisPlace(f"{open_rollout} is being sent in steps right now - finish it before sending {version}")

    def named_before():
        """The release all three places named before this send, when they named one and the same older release: the
        tidy keeps its waiting copy (a pull back publishes it again). None when unsure - a place had no list, the
        places differed, or this send repeats one (they named this version already): then the tidy removes nothing."""
        names = set(before.values())
        if len(before) != 3 or len(names) != 1:
            return None
        named = names.pop()
        if not isinstance(named, str) or not VERSION_RE.match(named) or version_key(named) >= version_key(version):
            return None
        return named

    check.named_before = named_before
    return check


def pull_back_guard(leaving, back):
    """A pull back (284) changes a place only while its list names the release that leaves - or already the one that
    comes back (the press repeated after a later place failed). A place that names anything else is left as it is."""
    def check(place_name, channel_dir):
        mf = os.path.join(channel_dir, 'manifest-v2.json')
        current = json.load(open(mf, encoding='utf-8-sig')).get('version', '') if os.path.exists(mf) else ''
        if current not in (leaving, back):
            raise NotForThisPlace(f'{place_name} gives everyone {current or "no release"}, not {leaving} - it was left as it is')
    return check


# A press in the words of the log and the e-mails.
PRESSED = {'send_in_steps': 'send in steps', 'to_everyone': 'give to everyone', 'to_beta': 'send to the beta PCs',
           'remove': 'remove', 'pull_back': 'pull back'}


def what_is_sent(req, again=False):
    """What a send puts at the places, checked against the releases as they are now: (the release's row, its version, its upload,
    the fingerprint of its list, the release in steps that is open or ''). again: the spare copy of a send that is done - a
    release that was pulled back reads so by then."""
    version, action, cand = req['version'], req['action'], req['candidate']
    # 284: a pull back sends the release given to everyone before this one again (to_candidate); the request's
    # own version is the one that leaves the lists. Every other press sends its own release.
    send_cand, send = cand, version
    if action == 'pull_back':
        send_cand = req.get('to_candidate') or {}
        send = str(send_cand.get('version') or '')
        if (channel_of(version) != 'stable' or cand['state'] != ('pulled_back' if again else 'everyone')
                or send != req.get('to_version') or not VERSION_RE.match(send) or channel_of(send) != 'stable'
                or version_key(send) >= version_key(version) or send_cand.get('state') != 'everyone'):
            raise Refused(f'{version} cannot be pulled back to {send or "no release"} - the request does not fit '
                          f'the releases as they are now')
    if not send_cand['check_ok']:
        raise Refused(f'{send} did not pass the signature check: {send_cand["check_says"]}')
    upload, release_sha = parse_staged(send_cand)
    # The request must fit the release's channel (189 refuses the others before they are queued; checked again
    # here, as a request put straight into the table would not pass through it).
    if (action == 'to_beta') != (channel_of(version) == 'beta'):
        raise Refused(f'{version} is a {channel_of(version)} release - "{PRESSED.get(action, action)}" is not for it')
    open_rollout = db("SELECT coalesce((SELECT version FROM public.release_rollouts "
                      "WHERE channel = 'stable' AND finished_at IS NULL LIMIT 1), '');")
    if action == 'pull_back' and open_rollout:
        raise Refused(f'{open_rollout} is being sent in steps - withdraw it (or give it to everyone) before a '
                      f'pull back')
    return send_cand, send, upload, release_sha, open_rollout


def spare_trouble(keys):
    """'' when Codeberg answers steadily, else what it did instead, in plain words. Only its two doors are asked - the one git
    reads through and the one it writes through, signed in as the send itself is (job 12) - and nothing is sent. More than once:
    on 2026-12-27 one answer came in 0.2 s and the next one not at all, for hours."""
    if not (keys.get('CODEBERG_TOKEN') or keys.get('CODEBERG_REMOTE')):
        return 'our server has no key for it'
    at = urllib.parse.urlsplit(codeberg_remote(keys))
    door = f'{at.scheme}://{at.netloc.rpartition("@")[2]}{at.path}'
    key = base64.b64encode(f'{at.username}:{at.password}'.encode()).decode()
    for look in range(SPARE_ROUNDS):
        if look:
            time.sleep(SPARE_PAUSE_S)
        for service in ('git-upload-pack', 'git-receive-pack'):
            started = time.monotonic()
            req = urllib.request.Request(f'{door}/info/refs?service={service}', headers={'User-Agent': 'tagpulse-release-publisher'})
            req.add_unredirected_header('Authorization', f'Basic {key}')        # for this place alone, wherever it sends us
            try:
                with urllib.request.urlopen(req, timeout=SPARE_LIMIT_S) as r:
                    r.read(1 << 16)
                    code = r.status
            except urllib.error.HTTPError as e:
                code = e.code
            except (urllib.error.URLError, OSError, http.client.HTTPException) as e:
                return f'it did not answer our server ({getattr(e, "reason", None) or e or type(e).__name__})'
            if code in (401, 403):
                return f'it does not accept our key (error {code})'
            if code != 200:
                return f'it answered our server with error {code}'
            if time.monotonic() - started > SPARE_LIMIT_S:
                return f'it answered our server only after more than {SPARE_LIMIT_S} seconds'
    return ''


def heartbeat(ready):
    db(f'SELECT private.release_job_heartbeat({sql_text(JOB_VERSION)}, {sql_text(json.dumps(ready))}::jsonb);')


def finish_spare(keys, runner, ready):
    """The spare copy at Codeberg of a release that is out (migration 315), while no press waits: the server says which send is
    owed (release_job_owed), Codeberg is looked at first, and only when it answers steadily the runner gets the same order again:
    GitHub says that it holds the release, our download server takes the same files once more, Codeberg gets what it lacks. Only
    Codeberg's line of that send is written; when it is tried next is the server's rule (release_job_spare)."""
    req = db_json('SELECT private.release_job_owed();')
    if not req:
        return
    rid, version, action = req['id'], req['version'], req['action']

    def says(what, text):
        db(f'SELECT private.release_job_spare({rid}, {sql_text(what)}, {sql_text(str(text)[:1500])});')

    trouble = spare_trouble(keys)
    if trouble:
        says('no answer', trouble)
        return
    log(f'request {rid}: the spare copy of {version} at {SPARE} is sent again')
    says('sending', 'our server is sending it there again')
    beat = [time.monotonic()]

    def alive(_began, _told):
        """This job's sign of life: without one the window says after 5 minutes that it does not run."""
        if time.monotonic() - beat[0] < SPARE_BEAT_S:
            return
        beat[0] = time.monotonic()
        try:
            heartbeat(ready)
        except Exception as e:      # never the end of a send
            log(f'request {rid}: the sign of life could not be written: {e}')

    try:
        send_cand, send, upload, release_sha, open_rollout = what_is_sent(req, again=True)
        result = runner.order(action, version, upload, release_sha, open_rollout, on_look=alive)
        places = result.get('places') if isinstance(result.get('places'), dict) else {}
        place = places.get(SPARE) if isinstance(places.get(SPARE), dict) else {}
        said = str(place.get('says') or result.get('says') or 'the runner did not say')
        state = 'ok' if place.get('state') == 'ok' else 'failed'
        if state == 'ok':
            said = f'{said}; {read_back_here(keys, send_cand, send, action, SPARE)}'
    except Refused as e:
        state, said = 'failed', str(e)
    says(state, said)
    log(f'request {rid}: the spare copy of {version} at {SPARE}: {"DONE" if state == "ok" else "FAILED"} - {said}')


def cmd_run():
    keys = read_keys()
    runner = Runner(keys)
    up = runner.ready()
    # The places and the checker live in the runner now: one answer for all four (the pop-up's "ready" line).
    ready = {'github': up, 'codeberg': up, 'r2': up, 'checker': up}
    heartbeat(ready)
    # This job holds the lock (main), so a request that still stands as "running" is nobody's: the run that carried it out is
    # gone. Without migration 307 there is no such clearing - and that must not keep the job from its work.
    try:
        lost = db('SELECT private.release_job_lost();')
        if lost not in ('', '0'):
            log(f'{lost} request(s) left behind by a run that was interrupted: ended with what is known of them')
    except Refused as e:
        log(f'requests left behind could not be looked for: {e}')
    req = db_json('SELECT private.release_job_take();')
    if not req:
        # No press waits: the time for a spare copy that Codeberg still lacks. (Without migration 315 there is no such thing, and
        # that must not keep the job from its work.)
        if up:
            try:
                finish_spare(keys, runner, ready)
            except Refused as e:
                log(f'the spare copy could not be looked after: {e}')
        return
    rid, version, action, who = req['id'], req['version'], req['action'], req['requested_by']
    what = PRESSED.get(action, action)
    log(f'request {rid}: {who} asked to {what} {version}')
    mail(f'TagPulse release {version}: {who} pressed "{what}"',
         f'{who} pressed "{what}" for TagPulse {version} at {req["requested_at"]}.\n' +
         ('Our runner at GitHub is deleting its files in the waiting area now.' if action == 'remove' else
          'Our runner at GitHub is carrying it out now; the dashboard shows the result per place.'))
    ok, results, look = True, [], Look(rid)
    try:
        look.begin('runner')
        if not up:
            raise Refused('not ready: the runner at GitHub cannot be reached with the host\'s key, or its workflow or '
                          'program is not in the feed repository, or GitHub cannot read the workflow')
        cand = req['candidate']
        if action == 'remove':
            # Only a release that was never sent (191 queues nothing else; checked again here, as a request put straight
            # into the table would not pass through it). The runner deletes every waiting file of the version and lists
            # the folder again; a release prepared the old way has none there - its files on this host went with the
            # old route (install.sh v4).
            if cand['state'] != 'waiting':
                raise Refused(f'{version} was sent ({cand["state"]}) - only a release that was never sent can be removed')
            result = runner.order('remove', version, '', '', '', on_look=look.runner)
            look.runner(True, result)
            if not result.get('ok'):
                raise Refused(str(result.get('says') or 'the runner did not say what it removed'))
            says = str(result.get('says', ''))[:1500]
        else:
            send_cand, send, upload, release_sha, open_rollout = what_is_sent(req)
            result = runner.order(action, version, upload, release_sha, open_rollout, on_look=look.runner)
            look.runner(True, result)
            places = result.get('places') if isinstance(result.get('places'), dict) else {}
            if not places:
                raise Refused(str(result.get('says') or 'the runner said nothing per place'))
            look.begin('readback')
            for name in PLACES:
                p = places.get(name) if isinstance(places.get(name), dict) else {}
                state, said = str(p.get('state', 'not started')), str(p.get('says', 'the runner did not say'))[:1500]
                if state == 'ok':
                    try:
                        said = f'{said}; {read_back_here(keys, send_cand, send, action, name)}'
                    except Refused as e:
                        state, said = 'failed', f'{said}; {e}'
                elif state not in ('failed', 'not started'):
                    state = 'failed'        # 'uploaded' and not read back: not confirmed
                ok = ok and state == 'ok'
                db(f'SELECT private.release_job_place({rid}, {sql_text(name)}, {sql_text(state)}, {sql_text(said)});')
                results.append(f'{name}: {"OK" if state == "ok" else state.upper()} - {said}')
                look.tell()
            look.end('readback', 'ok' if ok else 'failed')
            says = ('all three places confirmed' if ok else 'not every place confirmed') + ' - ' + '; '.join(results)
            if ok and result.get('tidy'):
                says += f' - waiting area: {str(result["tidy"])[:500]}'
    except Refused as e:
        ok, says = False, str(e)
    db(f'SELECT private.release_job_finish({rid}, {"true" if ok else "false"}, {sql_text(says)});')
    # The server judged it (315): a send that lacks only the spare copy is done. Said here in its own words.
    done = ok or db(f'SELECT status FROM public.release_publish_requests WHERE id = {rid};') == 'done'
    word = 'DONE' if ok else f'DONE, but {SPARE} FAILED' if done else 'FAILED'
    log(f'request {rid}: {word} - {says}')
    mail(f'TagPulse release {version}: {word} ({what})', says)


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in ('register', 'run', 'ready', 'runner', 'make-pinned-ca'):
        print(__doc__)
        return 2
    try:
        if sys.argv[1] == 'make-pinned-ca':
            make_pinned_ca()
            return 0
        if sys.argv[1] == 'ready':
            if Runner(read_keys()).ready():
                print(f'ready: {RUNNER_WORKFLOW} and {RUNNER_PROGRAM} are in {RUNNER_REPO}, the key reads them, and '
                      f'GitHub reads the workflow and has it switched on')
                return 0
            print(f'NOT ready: {RUNNER_REPO} cannot be read with this host\'s GITHUB_TOKEN, or {RUNNER_WORKFLOW} / '
                  f'{RUNNER_PROGRAM} is not in it yet, or GitHub cannot read the workflow or has it switched off '
                  f'(its Actions page says why)')
            return 1
        if sys.argv[1] == 'runner':
            cmd_runner()            # always 0: the result file says how it went
            return 0
        with open(LOCK_FILE, 'w') as lock:
            if sys.argv[1] == 'run':
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    return 0            # the previous minute's run is still publishing
                cmd_run()
            else:
                fcntl.flock(lock, fcntl.LOCK_EX)   # a registration waits until a publish in progress has finished
                cmd_register(sys.stdin.read())
        return 0
    except Refused as e:
        print(f'REFUSED: {e}')
        log(f'REFUSED: {e}')
        return 1


if __name__ == '__main__':
    sys.exit(main())
