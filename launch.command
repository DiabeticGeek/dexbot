#!/bin/bash
# Launch SolanaBot — backend + frontend
# Double-click this file to start everything

cd /Users/ralphwinsser/Pinescript/SolanaBot

# Kill anything on ports 6500/6501
lsof -ti:6500 -ti:6501 | xargs kill -9 2>/dev/null

# Start backend
osascript -e 'tell app "Terminal"
    do script "cd /Users/ralphwinsser/Pinescript/SolanaBot && python3 -m uvicorn app.main:app --host 0.0.0.0 --port 6500"
end tell'

# Start frontend
osascript -e 'tell app "Terminal"
    do script "cd /Users/ralphwinsser/Pinescript/SolanaBot/frontend && npx vite --host --port 6501"
end tell'

# Open browser after 3 seconds
sleep 3
open http://localhost:6501
