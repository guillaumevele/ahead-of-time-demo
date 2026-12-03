#!/bin/zsh
# Lance Mistral Vibe dans ce projet avec le bon profil.
#   scripts/vibe-aot.sh                              -> profil opérateur (prévoir, analyser, proposer)
#   AOT_AGENT=aot-constructeur scripts/vibe-aot.sh   -> profil constructeur (écrire le code)
#   scripts/vibe-aot.sh -p "question"                -> une question sans interface (headless)
# Le traçage Langfuse est fait par le serveur MCP (chaque appel d'outil), avec les clés lues dans
# ~/.config/langfuse/credentials.env via AOT_LANGFUSE_FILE dans ~/.vibe/config.toml.
# (L'export OpenTelemetry natif de Vibe 3.2.1 n'a rien envoyé à Langfuse lors de l'essai du 03/12.)
set -euo pipefail
cd "${0:A:h}/.."
exec vibe --agent "${AOT_AGENT:-aot-operateur}" "$@"
