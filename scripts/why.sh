#!/bin/bash
# why — ask the startup question through n8n, right now.
# Fires the PRODUCTION webhook (workflow must be active).
curl --silent --show-error --max-time 240 -X POST http://127.0.0.1:5678/webhook/startup-why
echo
