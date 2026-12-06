#!/bin/bash
sed -i 's/-Xms512m -Xmx512m -Xmn256m/-Xms128m -Xmx256m -Xmn64m/g' bin/docker-startup.sh
sleep 10
exec sh bin/docker-startup.sh