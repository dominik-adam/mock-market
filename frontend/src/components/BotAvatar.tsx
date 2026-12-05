import type { BotMeta } from "../api";

export function BotAvatar({
  bot,
  size = 40,
}: {
  bot: Pick<BotMeta, "emoji" | "color" | "name">;
  size?: number;
}) {
  return (
    <span
      className="bot-avatar"
      style={{
        width: size,
        height: size,
        fontSize: size * 0.55,
        background: `${bot.color}33`,
        borderColor: bot.color,
      }}
      aria-hidden
      title={bot.name}
    >
      {bot.emoji}
    </span>
  );
}

export function BotTag() {
  return <span className="tag bot-tag">BOT</span>;
}
