#!/bin/bash
chmod 777 nacos.sh;
chmod 777 wkcrm.sh;
chmod 777 mysql.sh;
chmod -R 777 ./;
docker compose up -d
echo " ------------ 系统正在启动，启动过程大约需要10分钟。请稍后访问 http://127.0.0.1:8088/  ------------ ";
