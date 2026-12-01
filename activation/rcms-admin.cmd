@echo off
pushd "%~dp0.." || exit /b 1
python -m activation.admin %*
set "rcms_admin_result=%ERRORLEVEL%"
popd
exit /b %rcms_admin_result%
