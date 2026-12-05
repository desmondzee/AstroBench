#!/bin/sh
# agy PreToolUse hook (installed by the Dockerfile, wired up in hooks.json): AstroBench forbids generative
# models. The runner's --settings deny generate_image for the main agent and its `self` subagents, but agy's
# built-in `image-generator` subagent still has it, so this denies generate_image and any invoke_subagent /
# define_subagent call whose type, name or role names an image subagent. Everything else is allowed.
input=$(cat)
deny() { printf '{"decision":"deny","reason":"%s"}\n' "$1"; exit 0; }
name=$(printf '%s' "$input" | grep -o '"name" *: *"[^"]*"' | head -n 1 | sed 's/.*"\([^"]*\)"$/\1/')
case "$name" in
  *generate_image) deny "Image generation is not allowed in this benchmark." ;;
  *invoke_subagent|*define_subagent)
    if printf '%s' "$input" | tr -d '\n' | grep -qi '"\(TypeName\|type_name\|name\|Role\)" *: *"[^"]*imag'; then
      deny "Image-generation subagents are not allowed in this benchmark."
    fi ;;
esac
printf '{"decision":"allow"}\n'
