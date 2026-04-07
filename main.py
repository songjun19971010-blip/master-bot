import os
import logging
import requests
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler, ContextTypes
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# ── 配置 ──────────────────────────────────────────────────────────────────
TELEGRAM_TOKEN  = os.getenv("MASTER_BOT_TOKEN")
RAILWAY_TOKEN   = os.getenv("RAILWAY_TOKEN")
ADMIN_IDS       = [int(x) for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip()]

RAILWAY_GQL = "https://backboard.railway.app/graphql/v2"

PROJECTS = {
    "health-bot": {
        "name":       "🏥 Health Bot",
        "project_id": "367d87aa-7338-452c-b53b-f3f07738fdcb",
        "service_id": "73237aa1-6546-4ecd-b686-1b5a35561661",
        "url":        "https://health-bot-production.up.railway.app",
    },
    "xianyu": {
        "name":       "🦊 Xianyu Agent",
        "project_id": "9e8f1946-0b81-4803-a830-8dd083ace693",
        "service_id": "712921b7-406f-4a7d-b898-d5e6fc2aae74",
        "url":        "https://xianyu-agent-production.up.railway.app",
    },
}

# ── Railway API ────────────────────────────────────────────────────────────
def railway_gql(query: str, variables: dict = None):
    headers = {
        "Authorization": f"Bearer {RAILWAY_TOKEN}",
        "Content-Type":  "application/json",
    }
    payload = {"query": query, "variables": variables or {}}
    resp = requests.post(RAILWAY_GQL, json=payload, headers=headers, timeout=15)
    resp.raise_for_status()
    return resp.json()

def get_service_status(project_id: str, service_id: str) -> dict:
    """获取服务最新部署状态"""
    query = """
    query($projectId: String!, $serviceId: String!) {
        deployments(
            input: { projectId: $projectId, serviceId: $serviceId }
            first: 1
        ) {
            edges {
                node {
                    id
                    status
                    createdAt
                    url
                }
            }
        }
    }
    """
    try:
        data = railway_gql(query, {"projectId": project_id, "serviceId": service_id})
        edges = data.get("data", {}).get("deployments", {}).get("edges", [])
        if edges:
            return edges[0]["node"]
        return {}
    except Exception as e:
        logger.error(f"获取状态失败: {e}")
        return {}

def redeploy_service(project_id: str, service_id: str, environment_id: str = None) -> bool:
    """触发服务重新部署"""
    # 先获取最新 deployment id
    query_get = """
    query($projectId: String!, $serviceId: String!) {
        deployments(
            input: { projectId: $projectId, serviceId: $serviceId }
            first: 1
        ) {
            edges { node { id } }
        }
    }
    """
    try:
        data = railway_gql(query_get, {"projectId": project_id, "serviceId": service_id})
        edges = data.get("data", {}).get("deployments", {}).get("edges", [])
        if not edges:
            return False
        deployment_id = edges[0]["node"]["id"]

        # 触发 redeploy
        mutation = """
        mutation($id: String!) {
            deploymentRedeploy(id: $id)
        }
        """
        result = railway_gql(mutation, {"id": deployment_id})
        return bool(result.get("data", {}).get("deploymentRedeploy"))
    except Exception as e:
        logger.error(f"重新部署失败: {e}")
        return False

def format_status(status: str) -> str:
    STATUS_MAP = {
        "SUCCESS":    "✅ 运行中",
        "FAILED":     "❌ 失败",
        "CRASHED":    "💥 崩溃",
        "BUILDING":   "🔨 构建中",
        "DEPLOYING":  "🚀 部署中",
        "REMOVED":    "🗑 已移除",
        "SLEEPING":   "😴 休眠中",
        "WAITING":    "⏳ 等待中",
        "SKIPPED":    "⏭ 已跳过",
    }
    return STATUS_MAP.get(status, f"❓ {status}")

# ── 权限检查 ───────────────────────────────────────────────────────────────
def is_admin(user_id: int) -> bool:
    return user_id in ADMIN_IDS

# ── 主菜单 ────────────────────────────────────────────────────────────────
def main_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📊 查看所有状态", callback_data="status_all")],
        [
            InlineKeyboardButton("🏥 Health Bot", callback_data="menu_health-bot"),
            InlineKeyboardButton("🦊 Xianyu", callback_data="menu_xianyu"),
        ],
    ])

def project_keyboard(key: str):
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📊 查看状态", callback_data=f"status_{key}")],
        [InlineKeyboardButton("🔄 重新部署", callback_data=f"redeploy_{key}")],
        [InlineKeyboardButton("🔙 返回", callback_data="main")],
    ])

# ── 命令处理 ──────────────────────────────────────────────────────────────
async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return await update.message.reply_text("⛔ 无权限")
    await update.message.reply_text(
        "🎛 *SDS Master Control*\n\n统一管理所有 Railway 项目",
        parse_mode="Markdown",
        reply_markup=main_keyboard()
    )

async def cmd_status(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return await update.message.reply_text("⛔ 无权限")
    await _send_all_status(update.message.reply_text)

async def _send_all_status(reply_func):
    lines = ["📊 *所有项目状态*\n"]
    for key, proj in PROJECTS.items():
        node = get_service_status(proj["project_id"], proj["service_id"])
        if node:
            status_str = format_status(node.get("status", "UNKNOWN"))
            created = node.get("createdAt", "")[:16].replace("T", " ")
            lines.append(f"{proj['name']}\n状态：{status_str}\n最后部署：{created}\n")
        else:
            lines.append(f"{proj['name']}\n状态：❓ 无法获取\n")
    await reply_func("\n".join(lines), parse_mode="Markdown")

# ── 按钮回调 ──────────────────────────────────────────────────────────────
async def on_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    if not is_admin(query.from_user.id):
        return await query.edit_message_text("⛔ 无权限")

    data = query.data

    if data == "main":
        await query.edit_message_text(
            "🎛 *SDS Master Control*\n\n统一管理所有 Railway 项目",
            parse_mode="Markdown",
            reply_markup=main_keyboard()
        )

    elif data == "status_all":
        lines = ["📊 *所有项目状态*\n"]
        for key, proj in PROJECTS.items():
            node = get_service_status(proj["project_id"], proj["service_id"])
            if node:
                status_str = format_status(node.get("status", "UNKNOWN"))
                created = node.get("createdAt", "")[:16].replace("T", " ")
                lines.append(f"{proj['name']}\n状态：{status_str}\n最后部署：{created}\n")
            else:
                lines.append(f"{proj['name']}\n状态：❓ 无法获取\n")
        await query.edit_message_text(
            "\n".join(lines),
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("🔙 返回", callback_data="main")
            ]])
        )

    elif data.startswith("menu_"):
        key = data[5:]
        proj = PROJECTS.get(key)
        if not proj:
            return
        await query.edit_message_text(
            f"{proj['name']}",
            reply_markup=project_keyboard(key)
        )

    elif data.startswith("status_") and data != "status_all":
        key = data[7:]
        proj = PROJECTS.get(key)
        if not proj:
            return
        await query.edit_message_text(f"⏳ 正在获取 {proj['name']} 状态…")
        node = get_service_status(proj["project_id"], proj["service_id"])
        if node:
            status_str = format_status(node.get("status", "UNKNOWN"))
            created = node.get("createdAt", "")[:16].replace("T", " ")
            text = (
                f"{proj['name']}\n\n"
                f"状态：{status_str}\n"
                f"最后部署：{created}\n"
                f"Deployment ID：`{node.get('id', 'N/A')}`"
            )
        else:
            text = f"{proj['name']}\n\n❓ 无法获取状态"
        await query.edit_message_text(
            text,
            parse_mode="Markdown",
            reply_markup=project_keyboard(key)
        )

    elif data.startswith("redeploy_"):
        key = data[9:]
        proj = PROJECTS.get(key)
        if not proj:
            return
        await query.edit_message_text(f"🚀 正在触发 {proj['name']} 重新部署…")
        success = redeploy_service(proj["project_id"], proj["service_id"])
        if success:
            text = f"✅ {proj['name']} 重新部署已触发！\n\n通常需要 1~3 分钟完成。"
        else:
            text = f"❌ {proj['name']} 重新部署失败，请检查 Railway 控制台。"
        await query.edit_message_text(
            text,
            reply_markup=project_keyboard(key)
        )

# ── 启动 ──────────────────────────────────────────────────────────────────
def main():
    app = Application.builder().token(TELEGRAM_TOKEN).build()
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("status", cmd_status))
    app.add_handler(CallbackQueryHandler(on_callback))
    logger.info("Master Control Bot 启动中…")
    app.run_polling(drop_pending_updates=True)

if __name__ == "__main__":
    main()