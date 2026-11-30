-- Only on machines where dictation is set up (scripts/dictate-setup.sh)
if is_file_exists(HOME .. "/.local/share/dictate/.venv/bin/python") then
    hl.on("hyprland.start", function ()
        -- Push-to-talk dictation daemon (keeps Whisper loaded, on the GPU if there is one)
        hl.exec_cmd("$HOME/.config/hypr/custom/scripts/dictate.sh daemon")
        -- Overlay the voice assistant draws on (circles/arrows/boxes, see scripts/ask.py)
        hl.exec_cmd("qs -p $HOME/.config/hypr/custom/overlay")
    end)
end
