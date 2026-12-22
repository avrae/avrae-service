import logging
import sys

import d20
from ddtrace.trace import TraceFilter, tracer
from flask import Flask, request
from flask_cors import CORS
from flask_pymongo import PyMongo

import config
from blueprints.bot import bot
from blueprints.characters import characters
from blueprints.customizations import customizations
from blueprints.discord import discord
from blueprints.gamedata import gamedata
from blueprints.homebrew.items import items
from blueprints.homebrew.spells import spells
from blueprints.workshop import workshop
from gamedata.compendium import compendium
from lib import elasticsearch, errors
from lib.auth import requires_auth
from lib.discord import discord_token_for, get_user_info
from lib.redisIO import RedisIO
from lib.utils import jsonify

# app init
app = Flask(__name__)
app.rdb = rdb = RedisIO(config.REDIS_URL)
app.mdb = mdb = PyMongo(app, config.MONGO_URL).db

CORS(app)


# datadog init
class RenameFlaskHandlers(TraceFilter):
    """
    ddtrace names each Flask view and hook span after its endpoint, giving one operation name per route.
    Collapse them into one name to stay under Datadog's operation-name limit; the original stays in a tag.
    """

    def process_trace(self, trace):
        for span in trace:
            if span.get_tag("component") == "flask" and not span.name.startswith("flask."):
                span.set_tag("flask.handler", span.name)
                span.name = "flask.handler"
        return trace


tracer.configure(trace_processors=[RenameFlaskHandlers()])

# logging init
log_formatter = logging.Formatter("%(levelname)s:%(name)s: %(message)s")
handler = logging.StreamHandler(sys.stdout)
handler.setFormatter(log_formatter)
logger = logging.getLogger()
logger.setLevel(logging.INFO)
logger.addHandler(handler)


# routes
@app.route("/", methods=["GET"])
def hello_world():
    return "Hello World!"


@app.route("/user", methods=["GET"])
@requires_auth
def user(the_user):
    info = get_user_info(discord_token_for(the_user.id))
    data = {
        "username": info.username,
        "discriminator": info.discriminator,
        "id": info.id,
        "avatarUrl": info.get_avatar_url(),
    }
    return jsonify(data)


@app.route("/userStats", methods=["GET"])
@requires_auth
def user_stats(the_user):
    data = {
        "numCharacters": app.mdb.characters.count_documents({"owner": the_user.id}),
        "numCustomizations": sum(
            (
                app.mdb.aliases.count_documents({"owner": the_user.id}),
                app.mdb.snippets.count_documents({"owner": the_user.id}),
            )
        ),
    }
    return jsonify(data)


@app.route("/roll", methods=["GET"])
def roll():
    to_roll = request.args.get("dice") or "1d20"
    adv = request.args.get("adv", 0)
    try:
        rolled = d20.roll(to_roll, advantage=adv)
    except Exception as e:
        result = {"success": False, "error": str(e)}
    else:
        result = {
            "success": True,
            "total": rolled.total,
            "result": rolled.result,
            "is_crit": rolled.crit,
            "repr": repr(rolled),
        }

    return jsonify(result)


app.register_blueprint(characters, url_prefix="/characters")
app.register_blueprint(customizations, url_prefix="/customizations")
app.register_blueprint(bot, url_prefix="/bot")
app.register_blueprint(discord, url_prefix="/discord")
app.register_blueprint(gamedata, url_prefix="/gamedata")
app.register_blueprint(items, url_prefix="/homebrew/items")
app.register_blueprint(spells, url_prefix="/homebrew/spells")
app.register_blueprint(workshop, url_prefix="/workshop")

errors.register_error_handlers(app)

compendium.reload(mdb)
elasticsearch.init()

if __name__ == "__main__":
    app.run()
