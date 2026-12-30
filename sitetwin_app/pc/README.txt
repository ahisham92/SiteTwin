SiteTwin Renderer
=================

Makes SiteTwin's free films on this PC. You still ask for the film on the website; this PC
renders it and sends it back to the Film tab.

1. Unzip this folder anywhere (right-click > Extract All).
2. Double-click "Install SiteTwin Renderer".
3. Paste the worker token when asked (the SITETWIN_WORKER_TOKEN set on the website), and the
   Sketchfab token and Google key if you have them (Enter skips them).

No admin rights are needed: everything goes in %LOCALAPPDATA%\SiteTwinRenderer. The first
install downloads about 1 GB. It then starts by itself whenever you sign in to Windows (a
small "SiteTwin Renderer" window in the taskbar). Keep the PC on while a film is made; it
stops the PC from sleeping only while it renders.

A PC with an NVIDIA graphics card is fastest. Without one it still works, but slowly
(a preview is fine, a draft takes many hours).

To stop it: close its window. To remove it: delete the "SiteTwin Renderer" shortcuts on the
desktop and in the Startup folder (Win+R, shell:startup), and the folder above.
If Windows blocks the installer ("running scripts is disabled"), your company's IT settings
do not allow it: ask IT to allow it, or use the paid cloud GPUs on the website.
