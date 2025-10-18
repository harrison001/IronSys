# create_remote_repo_git.sh
#!/bin/bash
if [ -z "$1" ]; then
  echo "Usage: ./create_remote_repo_git.sh <project-name>"
  exit 1
fi
ssh root@diskstation.tail8ff3be.ts.net "mkdir -p /volume1/gitrepos/$1.git && cd /volume1/gitrepos/$1.git && git init --bare"
echo "✅ Remote repo created: ssh://root@diskstation.tail8ff3be.ts.net/volume1/gitrepos/$1.git"
