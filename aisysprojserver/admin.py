import subprocess

from flask import g, jsonify, request
from sqlalchemy import Select, select, text
from werkzeug.exceptions import NotFound

from aisysprojserver import config, models
from aisysprojserver.active_env import ActiveEnvironment, get_all_active_envs
from aisysprojserver.agent_account import get_all_agentaccounts_for_env
from aisysprojserver.agent_data import get_all_agentdata, AgentData
from aisysprojserver.authentication import require_admin_auth
from aisysprojserver.group import get_all_groups
from aisysprojserver.telemetry import MonitoredBlueprint
from aisysprojserver.website import cache

ERROR_BUFFER: list[str] = []

bp = MonitoredBlueprint('admin', __name__)


@bp.route('/diskusage')
def diskusage():
    g.isJSON = True
    require_admin_auth()
    return jsonify(subprocess.check_output(['du', '-h', '--max-depth=1'], cwd=config.get().PERSISTENT).decode() +
                   subprocess.check_output(['ls', '-lh'], cwd=config.get().PERSISTENT).decode())


@bp.route('/errors')
def errors():
    g.isJSON = True
    require_admin_auth()
    return jsonify(ERROR_BUFFER)


def get_results(env_ids: list[str]) -> dict[str, dict[str, dict]]:
    result: dict[str, dict[str, dict]] = {env_id: {} for env_id in env_ids}
    m = models.AgentDataModel
    query: Select = select(
        m.identifier, m.environment, m.best_rating, m.fully_evaluated, m.total_runs
    ).where(m.environment.in_(result))

    with models.Session() as session:
        for identifier, env_id, rating, fully_evaluated, total_runs in session.execute(query):
            result[env_id][identifier.split('/', 1)[1]] = {
                'rating': rating,
                'fully-evaluated': bool(fully_evaluated),
                'total-runs': total_runs,
            }
    return result


@bp.route('/results/<env_id>')
@cache.cached(timeout=10)
def results_env(env_id: str):
    g.isJSON = True
    if not ActiveEnvironment(env_id).exists():
        raise NotFound()
    return jsonify(get_results([env_id])[env_id])


@bp.route('/results')
@cache.cached(timeout=10)
def results():
    g.isJSON = True
    return jsonify(get_results([ae.identifier for ae in get_all_active_envs()]))


@bp.route('/removenonrecentruns')
def removenonrecentruns():
    g.isJSON = True
    require_admin_auth()
    content = request.get_json()
    if not (content and content['just-vacuum']):
        for agent_data in get_all_agentdata():
            agent_data.delete_nonrecent_runs()
    with models.Session() as session:
        session.execute(text('VACUUM'))
    return jsonify({'result': 'done'})


@bp.route('/getenvs')
def getenvs():
    g.isJSON = True
    require_admin_auth()
    result: dict[str, list[str]] = {}
    for ae in get_all_active_envs():
        result[ae.identifier] = []
    for group in get_all_groups():
        for env in group.get_envs():
            result[env.identifier].append(group.display_name)
    return jsonify(result)


@bp.route('/deleteunusedagents/<env_id>')
def deleteunusedagents(env_id: str):
    g.isJSON = True
    require_admin_auth()
    accounts = get_all_agentaccounts_for_env(env_id)
    for account in accounts:
        agent_data = AgentData(account.identifier)
        if not agent_data.exists():
            account.delete()
            continue
        if agent_data.to_agent_data_summary().total_number_of_runs == 0:
            account.delete()
            agent_data.delete()

    return jsonify({'result': 'done'})
