"""
Runs a list of cases of scripts/run_esmc.py, each in its own process (a queue), e.g. for a week without supervision.

* The first case selects the typical days (kmedoid), the other cases wait for it and read them.
* All the optima run first. A near-optimal case (<scenario>_epsilon_<direction>) starts only once all the optima are
  finished and its own optimum is solved (it reads the optimal cost in costs_opt.json). If that optimum is not
  solved, its near-optimal cases are skipped.
* A case that fails is run again with more robust solver options (RETRIES below), except when it reached the time
  limit (running it again would take as long) or when it is solved and only its outputs failed. After the last retry, the queue goes on with the next case.
* A case starts only if the free memory is above --min-free-gb (other users of the cluster may need memory).
* To stop the queue gracefully (the running case finishes, no new case starts): create the file STOP in
  case_studies/<regions>/, e.g. `touch case_studies/eu34/STOP`.

Logs: case_studies/<regions>/campaign_log.txt (start/end of each case, memory every 10 min) and the full log of
each case in case_studies/<regions>/<case>/run_log.txt.

Usage on the cluster (from the repository root):
    python3 scripts/run_campaign.py --min-free-gb 170          # all the cases, 1 at a time, 32 threads
    python3 scripts/run_campaign.py fre suf nua --min-free-gb 170
"""
import argparse
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from esmc.common import eu34_country_code_iso3166_alpha2, named_space_id

SCENARIOS = ['fre', 'suf', 'nua']
DIRECTIONS = ['epsilon_onshore_re', 'epsilon_local_biomass', 'epsilon_elec_grid']
# optima first, then each near-optimal direction for the 3 scenarios
DEFAULT_JOBS = SCENARIOS + [s + '_' + d for d in DIRECTIONS for s in SCENARIOS]

# solver options added at each attempt: first the default ones, then more robust barrier starts
# (baralg=1: infeasibility-estimate start, more robust against wrong infeasible diagnosis; aggregate=0: no aggregator)
RETRIES = ['', 'baralg=1', 'baralg=1 aggregate=0']
TIME_LIMIT = 3  # exit code of run_esmc.py when the time limit is reached
OUTPUTS_FAILED = 4  # exit code of run_esmc.py when the case is solved but its outputs failed (not solved again)

p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
p.add_argument('jobs', nargs='*', default=DEFAULT_JOBS)
p.add_argument('--workers', type=int, default=1, help='cases running at the same time (EU34: 1, CPLEX uses 130 GB)')
p.add_argument('--threads', type=int, default=32, help='solver threads per case')
p.add_argument('--min-free-gb', type=float, default=0, help='start a case only if this memory is free')
p.add_argument('--skip-ta', action='store_true', help='do not select the typical days again (they exist)')
p.add_argument('--external', action='store_true', help='close AMPL during the solve (less memory, one more generation)')
p.add_argument('--regions', nargs='*', default=None, help='regions (default: EU34), for tests')
p.add_argument('--tag', default='', help='suffix of the case study directories, for tests')
args = p.parse_args()

# directory of the regions, as in Esmc
regions = sorted(args.regions if args.regions else eu34_country_code_iso3166_alpha2)
space_id = '_'.join(regions)
space_dir = ROOT / 'case_studies' / named_space_id.get(space_id, space_id)
space_dir.mkdir(parents=True, exist_ok=True)
campaign_log = open(space_dir / ('campaign_log' + args.tag + '.txt'), 'a')
stop_file = space_dir / 'STOP'

SCENARIO_NAMES = {'fre': 'Fully renewable', 'suf': 'Sufficiency', 'nua': 'Nuclear Ambitious'}
DIRECTION_NAMES = {'epsilon_onshore_re': 'Onshore renewables', 'epsilon_local_biomass': 'Biomass use',
                   'epsilon_elec_grid': 'Electricity grid'}


def full_name(job):
    s, _, d = job.partition('_')
    return SCENARIO_NAMES.get(s, s) + (' - near-optimal: ' + DIRECTION_NAMES.get(d, d) if d else '')


def log(msg):
    line = datetime.now().strftime('%Y-%m-%d %H:%M:%S') + ' ' + msg
    print(line, flush=True)
    campaign_log.write(line + '\n')
    campaign_log.flush()


def free_gb():
    """Available memory (GB), from /proc/meminfo on Linux, else psutil, else infinite"""
    try:
        with open('/proc/meminfo') as f:
            for line in f:
                if line.startswith('MemAvailable:'):
                    return int(line.split()[1]) / 1024 ** 2
    except OSError:
        pass
    try:
        import psutil
        return psutil.virtual_memory().available / 1024 ** 3
    except ImportError:
        return float('inf')


def tree_gb(pid):
    """Memory (RSS, GB) of a process and its children (python, ampl, solver), if psutil is installed"""
    try:
        import psutil
        procs = [psutil.Process(pid)]
        procs += procs[0].children(recursive=True)
        total = 0
        for q in procs:
            try:
                total += q.memory_info().rss
            except psutil.Error:
                pass
        return total / 1024 ** 3
    except Exception:
        return float('nan')


log('Campaign: ' + ' '.join(args.jobs) + ' | workers ' + str(args.workers) + ', threads ' + str(args.threads)
    + (', external mode' if args.external else '') + ' | logs in ' + str(space_dir))

first = args.jobs[0]
pending = list(args.jobs)
attempts = {job: 0 for job in args.jobs}
running = dict()  # job -> (process, log file, start time)
done, failed, skipped = [], [], []
last_status = 0


def start(job):
    """Starts the next attempt of a case"""
    options = RETRIES[attempts[job]]
    attempts[job] += 1
    # the first case selects the typical days at its first attempt, then everybody reads them
    ta = 'kmedoid' if (job == first and attempts[job] == 1 and not args.skip_ta) else 'read'
    cmd = [sys.executable, str(ROOT / 'scripts' / 'run_esmc.py'), job, '--ta', ta, '--threads', str(args.threads)]
    if options:
        cmd += ['--extra-options', options]
    if args.external:
        cmd += ['--external']
    if args.regions:
        cmd += ['--regions'] + args.regions
    if args.tag:
        cmd += ['--tag', args.tag]
    case_dir = space_dir / (job + args.tag)
    case_dir.mkdir(parents=True, exist_ok=True)
    f = open(case_dir / 'run_log.txt', 'w' if attempts[job] == 1 else 'a')
    f.write('#' * 80 + '\n# ' + datetime.now().strftime('%Y-%m-%d %H:%M:%S') + ' attempt ' + str(attempts[job])
            + ': ' + ' '.join(cmd) + '\n' + '#' * 80 + '\n')
    f.flush()
    proc = subprocess.Popen(cmd, stdout=f, stderr=subprocess.STDOUT, cwd=str(ROOT))
    running[job] = (proc, f, time.time())
    log('START   ' + job + ' = ' + full_name(job) + ', attempt ' + str(attempts[job])
        + (' (extra options: ' + options + ')' if options else '') + ', pid ' + str(proc.pid)
        + ', free memory ' + '{:.0f}'.format(free_gb()) + ' GB')


def ready(job):
    """A case can start once the first case is finished. A near-optimal case waits until all the optima are finished
    (they come first) and needs its own optimum solved"""
    if job != first and first in pending + list(running):
        return False
    s, _, d = job.partition('_')
    if not d:
        return True
    optima_left = [j for j in pending + list(running) if '_' not in j]
    return not optima_left and (s not in args.jobs or s in done)


while pending or running:
    # finished cases
    for job in list(running):
        proc, f, t0 = running[job]
        rc = proc.poll()
        if rc is None:
            continue
        f.close()
        del running[job]
        h = '{:.1f} h'.format((time.time() - t0) / 3600)
        if rc == 0:
            done.append(job)
            log('DONE    ' + job + ' in ' + h)
        elif rc == OUTPUTS_FAILED:
            done.append(job)  # solved: its optimal cost is written, its near-optimal cases can run
            log('DONE    ' + job + ' in ' + h + ' BUT ITS OUTPUTS FAILED, see '
                + str(space_dir / (job + args.tag) / 'run_log.txt'))
        elif rc != TIME_LIMIT and attempts[job] < len(RETRIES):
            log('FAILED  ' + job + ' (exit code ' + str(rc) + ') after ' + h + ', it will run again')
            pending.insert(0, job)
        else:
            failed.append(job)
            log('FAILED  ' + job + ' (exit code ' + str(rc) + (', time limit' if rc == TIME_LIMIT else '')
                + ') after ' + h + ', attempt ' + str(attempts[job]) + ', see '
                + str(space_dir / (job + args.tag) / 'run_log.txt'))
    # near-optimal cases whose optimum is not solved
    for job in list(pending):
        s, _, d = job.partition('_')
        if d and (s in failed or s in skipped):
            pending.remove(job)
            skipped.append(job)
            log('SKIPPED ' + job + ' (its optimum ' + s + ' is not solved)')
    if stop_file.exists() and pending:
        log('STOP file found: no new case starts (not run: ' + ' '.join(pending) + ')')
        skipped += pending
        pending = []
    # start the next cases
    while pending and len(running) < args.workers:
        candidates = [j for j in pending if ready(j)]
        if not candidates or free_gb() < args.min_free_gb:
            break  # wait for a case to finish, or for memory
        pending.remove(candidates[0])
        start(candidates[0])
        time.sleep(5)
    # status every 10 min
    if time.time() - last_status > 600:
        last_status = time.time()
        status = ', '.join(j + ' {:.1f} h {:.0f} GB'.format((time.time() - t0) / 3600, tree_gb(pr.pid))
                           for j, (pr, f, t0) in running.items())
        log('status: running [' + status + '], free ' + '{:.0f}'.format(free_gb()) + ' GB, pending '
            + str(len(pending)) + ', done ' + str(len(done)) + ', failed ' + str(len(failed)))
    if pending or running:
        time.sleep(30)

log('Campaign finished. done: ' + ' '.join(done) + ' | failed: ' + ' '.join(failed) + ' | skipped: '
    + ' '.join(skipped))
