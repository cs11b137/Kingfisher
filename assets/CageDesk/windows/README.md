# CageProjects for Windows

1. 单独解压 CageProjects-Windows.zip。需要 Python 3.9+ 和支持 Linux 容器的本机 Docker Desktop。使用已启动的新版 GoldCage 桌面。无需把工具放进部署目录。
2. 双击 Projects.cmd，输入本机桌面端口，核对显示的用户名。按 1 添加只读项目，2 添加读写项目或修改权限，3 按文件夹名移除，4 自检，5 恢复。取消前关闭占用文件并让终端离开项目目录。
3. 重启后先执行恢复，再访问项目。记录在 %LOCALAPPDATA%\CageProjects\<实例编号>。list 仅查看保存记录。删除工具不会卸载项目。先取消映射，再按需清理记录。
4. 仅选择可信目录。只读限制直接写入，hostrun 仍有宿主机用户权限。助手短时使用 SYS_ADMIN，禁网，未开放 Docker 套接字。引擎拒绝挂载时停止，勿关闭隔离。
5. 在源码根目录执行 `python windows/build.py` 生成独立压缩包。命令行示例为 `powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\Projects.ps1 -Port 32801 -Action ro -Path "D:\Projects\demo"`。支持 list、ro、rw、remove、restore 和 check。
