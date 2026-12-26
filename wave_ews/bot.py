"""Crowdsourced drone early-warning Telegram bot (prototype).

Run:
    export BOT_TOKEN=123456:ABC...        # from @BotFather
    pip install -r requirements.txt
    python bot.py

Commands:
    /start      register + intro
    /report     file a sighting (also the menu button)
    /whereami   share/update your location (used to geofence alerts)
    /alerts     toggle whether you receive alerts
    /status     current active clusters (debug/ops view)
    /simulate   inject a synthetic incoming-drone cluster to test alerting
    /cancel     abort the current report
"""

from __future__ import annotations

import logging
import os
import time

from dotenv import load_dotenv
from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
    Update,
)
from telegram.ext import (
    Application,
    ApplicationBuilder,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)

import wave_ews.engine as engine
import wave_ews.geo as geo
from wave_ews.storage import STORE

load_dotenv()  # load BOT_TOKEN from .env if present

token = os.environ.get("BOT_TOKEN")
log_level = os.environ.get("LOG_LEVEL", "INFO").upper()
logging.basicConfig(
    format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=getattr(logging, log_level)
)
log = logging.getLogger("drone-ews")

# Conversation states
SENSE, COUNT, TYPE, DISTANCE, DIRECTION, LOCATION = range(6)

PROCESS_WINDOW_S = 20 * 60  # engine looks at the last 20 min of reports
PROCESS_INTERVAL_S = 20


# --------------------------------------------------------------------------
# Keyboards
# --------------------------------------------------------------------------
def _kb(rows):
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton(text, callback_data=data) for text, data in row] for row in rows]
    )


SENSE_KB = _kb([[("👂 Heard", "sense:heard"), ("👁 Saw", "sense:saw"), ("👂👁 Both", "sense:both")]])
COUNT_KB = _kb(
    [
        [("1", "count:1"), ("2–3", "count:2-3"), ("4+", "count:4+")],
        [("🐝 Swarm", "count:swarm"), ("? Unsure", "count:unsure")],
    ]
)
TYPE_KB = _kb(
    [[("Drone", "type:drone"), ("Rocket/Missile", "type:missile"), ("? Unsure", "type:unsure")]]
)
DIST_KB = _kb(
    [
        [("<1 km", "dist:<1 km"), ("1–3 km", "dist:1-3 km"), (">3 km", "dist:>3 km")],
        [("? Unsure", "dist:unsure")],
    ]
)
DIR_KB = _kb(
    [
        [("↖ NW", "dir:NW"), ("↑ N", "dir:N"), ("↗ NE", "dir:NE")],
        [("← W", "dir:W"), ("● Unsure", "dir:unsure"), ("→ E", "dir:E")],
        [("↙ SW", "dir:SW"), ("↓ S", "dir:S"), ("↘ SE", "dir:SE")],
    ]
)


def location_kb():
    return ReplyKeyboardMarkup(
        [
            [KeyboardButton("📍 Send my location", request_location=True)],
            ["Use saved location", "Skip"],
        ],
        resize_keyboard=True,
        one_time_keyboard=True,
    )


# --------------------------------------------------------------------------
# Basic commands
# --------------------------------------------------------------------------
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    u = update.effective_user
    STORE.get_user(u.id, u.full_name or u.username or "")
    await update.message.reply_text(
        "🛰️ *Drone Early-Warning*\n\n"
        "If you *hear or see* an enemy drone, tap /report. Several reports near each "
        "other let us estimate where it is and where it's heading, and warn people ahead.\n\n"
        "First, share your location with /whereami so you can receive alerts for your area.\n"
        "Toggle alerts anytime with /alerts.\n\n"
        "This is a prototype. Never rely on it as your only warning.",
        parse_mode="Markdown",
    )


async def whereami(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Send your location so alerts can be geofenced to your area.",
        reply_markup=ReplyKeyboardMarkup(
            [[KeyboardButton("📍 Send my location", request_location=True)], ["Cancel"]],
            resize_keyboard=True,
            one_time_keyboard=True,
        ),
    )


async def set_location_msg(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle a bare location message outside the report flow (/whereami)."""
    loc = update.message.location
    STORE.set_location(update.effective_user.id, loc.latitude, loc.longitude)
    await update.message.reply_text(
        "✅ Location saved. You'll get alerts for threats near you.",
        reply_markup=ReplyKeyboardRemove(),
    )


async def alerts_toggle(update: Update, context: ContextTypes.DEFAULT_TYPE):
    u = STORE.get_user(update.effective_user.id)
    u.subscribed = not u.subscribed
    await update.message.reply_text(
        f"🔔 Alerts are now *{'ON' if u.subscribed else 'OFF'}*.", parse_mode="Markdown"
    )


async def status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    reports = STORE.recent(PROCESS_WINDOW_S)
    assessments = engine.run(reports, STORE.users)
    if not assessments:
        await update.message.reply_text("No active reports in the last 20 minutes.")
        return
    lines = [f"*{len(reports)} reports* → {len(assessments)} cluster(s):\n"]
    for a in assessments[:8]:
        pos = f"{a.position[0]:.3f},{a.position[1]:.3f}" if a.position else "unknown"
        hdg = (
            f"{geo.nearest_compass(a.track.heading_deg)} @ {a.track.speed_kmh:.0f} km/h"
            if a.track and a.track.plausible
            else "track unknown"
        )
        icon = {"alert": "🔴", "watch": "🟠", "none": "⚪"}[a.tier]
        lines.append(
            f"{icon} {a.tier.upper()} score {a.score} · {a.n_reporters} reporters · "
            f"pos {pos} · {hdg}"
        )
    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


# --------------------------------------------------------------------------
# Report conversation
# --------------------------------------------------------------------------
async def report_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["draft"] = {}
    await update.message.reply_text(
        "Did you *hear* or *see* it?", reply_markup=SENSE_KB, parse_mode="Markdown"
    )
    return SENSE


async def on_sense(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    context.user_data["draft"]["sense"] = q.data.split(":", 1)[1]
    await q.edit_message_text("How many?", reply_markup=COUNT_KB)
    return COUNT


async def on_count(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    context.user_data["draft"]["count"] = q.data.split(":", 1)[1]
    await q.edit_message_text("What is it?", reply_markup=TYPE_KB)
    return TYPE


async def on_type(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    context.user_data["draft"]["threat_type"] = q.data.split(":", 1)[1]
    await q.edit_message_text("How close does it sound/look?", reply_markup=DIST_KB)
    return DISTANCE


async def on_distance(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    context.user_data["draft"]["distance_bucket"] = q.data.split(":", 1)[1]
    await q.edit_message_text(
        "Which direction is it? (point *from you toward* it)",
        reply_markup=DIR_KB,
        parse_mode="Markdown",
    )
    return DIRECTION


async def on_direction(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    val = q.data.split(":", 1)[1]
    context.user_data["draft"]["direction"] = None if val == "unsure" else geo.COMPASS[val]
    context.user_data["draft"]["direction_label"] = "unsure" if val == "unsure" else val
    await q.edit_message_text("Last step — your location:")
    await q.message.reply_text(
        "Share where *you* are so we can place the report.",
        reply_markup=location_kb(),
        parse_mode="Markdown",
    )
    return LOCATION


async def on_location(update: Update, context: ContextTypes.DEFAULT_TYPE):
    draft = context.user_data.get("draft", {})
    uid = update.effective_user.id
    msg = update.message

    if msg.location is not None:
        lat, lon = msg.location.latitude, msg.location.longitude
        STORE.set_location(uid, lat, lon)  # also refresh the user's own location
    elif msg.text == "Use saved location":
        u = STORE.get_user(uid)
        lat, lon = u.lat, u.lon
        if lat is None:
            await msg.reply_text("No saved location. Tap 📍 Send my location or Skip.")
            return LOCATION
    else:  # Skip
        lat, lon = None, None

    return await _finalize(update, context, draft, lat, lon)


async def _finalize(update, context, draft, lat, lon):
    uid = update.effective_user.id
    r = STORE.add_report(
        user_id=uid,
        sense=draft.get("sense", "heard"),
        count=draft.get("count", "unsure"),
        threat_type=draft.get("threat_type", "unsure"),
        distance_bucket=draft.get("distance_bucket", "unsure"),
        bearing_deg=draft.get("direction"),
        lat=lat,
        lon=lon,
    )
    dir_txt = draft.get("direction_label", "unsure")
    where = f"{lat:.3f},{lon:.3f}" if lat is not None else "no location (limited use)"
    await update.message.reply_text(
        f"✅ *Report #{r.report_id} logged.*\n"
        f"{r.threat_type} · {r.count} · {r.sense} · {r.distance_bucket} · dir {dir_txt}\n"
        f"📍 {where}\n\nStay safe. Report again if it changes.",
        reply_markup=ReplyKeyboardRemove(),
        parse_mode="Markdown",
    )
    context.user_data.pop("draft", None)
    return ConversationHandler.END


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.pop("draft", None)
    await update.message.reply_text("Cancelled.", reply_markup=ReplyKeyboardRemove())
    return ConversationHandler.END


# --------------------------------------------------------------------------
# Periodic processing + alert dispatch
# --------------------------------------------------------------------------
async def process_and_alert(context: ContextTypes.DEFAULT_TYPE):
    reports = STORE.recent(PROCESS_WINDOW_S)
    if len(reports) < 2:
        return
    assessments = engine.run(reports, STORE.users)
    subs = STORE.subscribers_with_location()
    for a in assessments:
        if a.tier != "alert" or a.key in STORE.alerted_keys:
            continue
        STORE.alerted_keys.add(a.key)
        targets = engine.targets_for(a, subs)
        if not targets:
            continue
        log.info(
            "ALERT key=%s score=%s reporters=%d targets=%d",
            a.key,
            a.score,
            a.n_reporters,
            len(targets),
        )
        for uid, level in targets.items():
            try:
                await context.bot.send_message(uid, _alert_text(a, level), parse_mode="Markdown")
            except Exception as exc:  # user may have blocked the bot
                log.warning("send to %s failed: %s", uid, exc)


def _alert_text(a: engine.Assessment, level: str) -> str:
    hdg = (
        f"heading *{geo.nearest_compass(a.track.heading_deg)}* at ~{a.track.speed_kmh:.0f} km/h"
        if a.track and a.track.plausible
        else "direction unclear"
    )
    pos = f"{a.position[0]:.3f}, {a.position[1]:.3f}" if a.position else "approx. unknown"
    if level == "alert":
        head = "🔴 *TAKE COVER — drone inbound*"
        tail = "It may be heading toward you. Seek shelter now."
    else:
        head = "🟠 *WATCH — drone activity nearby*"
        tail = "Be alert and ready to take cover."
    return (
        f"{head}\n\n"
        f"{a.n_reporters} reporters · confidence {int(a.score * 100)}%\n"
        f"Near {pos}, {hdg}.\n\n{tail}\n\n_Prototype alert — verify with official channels._"
    )


# --------------------------------------------------------------------------
# /simulate — inject a synthetic inbound cluster for testing
# --------------------------------------------------------------------------
async def simulate(update: Update, context: ContextTypes.DEFAULT_TYPE):
    u = STORE.get_user(update.effective_user.id)
    if u.lat is None:
        await update.message.reply_text("Set your location first with /whereami, then /simulate.")
        return
    now = time.time()
    # three fake observers a few km from the user, bearings converging north of them,
    # progressing over ~90s to imply a southbound track toward the user.
    base_lat, base_lon = u.lat + 0.08, u.lon + 0.03  # ~9 km NE of the user
    obs = [(-0.02, -0.02, 45.0), (0.0, 0.0, 10.0), (0.02, 0.02, 340.0)]
    for i, (dlat, dlon, brg) in enumerate(obs):
        STORE.add_report(
            user_id=900000 + i,
            sense="saw",
            count="2-3",
            threat_type="drone",
            distance_bucket="1-3 km",
            bearing_deg=brg,
            lat=base_lat + dlat,
            lon=base_lon + dlon,
            ts=now - (len(obs) - i) * 30,
        )
    await update.message.reply_text(
        "🧪 Injected 3 synthetic reports NE of you, tracking toward you. "
        "Watch for an alert within ~20s, or run /status."
    )


# --------------------------------------------------------------------------
# Wiring
# --------------------------------------------------------------------------
def build_app() -> Application:
    token = os.environ.get("BOT_TOKEN")
    if not token:
        raise SystemExit("Set BOT_TOKEN (get one from @BotFather).")
    app = ApplicationBuilder().token(token).build()

    conv = ConversationHandler(
        entry_points=[CommandHandler("report", report_start)],
        states={
            SENSE: [CallbackQueryHandler(on_sense, pattern=r"^sense:")],
            COUNT: [CallbackQueryHandler(on_count, pattern=r"^count:")],
            TYPE: [CallbackQueryHandler(on_type, pattern=r"^type:")],
            DISTANCE: [CallbackQueryHandler(on_distance, pattern=r"^dist:")],
            DIRECTION: [CallbackQueryHandler(on_direction, pattern=r"^dir:")],
            LOCATION: [
                MessageHandler(
                    filters.LOCATION | filters.Regex(r"^(Use saved location|Skip)$"), on_location
                )
            ],
        },
        fallbacks=[CommandHandler("cancel", cancel)],
    )

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("whereami", whereami))
    app.add_handler(CommandHandler("alerts", alerts_toggle))
    app.add_handler(CommandHandler("status", status))
    app.add_handler(CommandHandler("simulate", simulate))
    app.add_handler(conv)
    # bare location sent outside the report flow -> treat as /whereami
    app.add_handler(MessageHandler(filters.LOCATION, set_location_msg))

    app.job_queue.run_repeating(process_and_alert, interval=PROCESS_INTERVAL_S, first=10)
    return app


if __name__ == "__main__":
    build_app().run_polling(allowed_updates=Update.ALL_TYPES)
