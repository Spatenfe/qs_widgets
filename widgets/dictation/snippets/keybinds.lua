--# Push-to-talk dictation: hold CTRL + D, speak, release -> text is typed into the focused field
-- (note: this shadows Ctrl+D = EOF/logout in terminals). Only bound once dictation is set up
-- (scripts/dictate-setup.sh), so machines without it keep the normal Ctrl+D.
if is_file_exists(HOME .. "/.local/share/dictate/.venv/bin/python") then
    local dictate = "$HOME/.config/hypr/custom/scripts/dictate.sh"
    hl.bind("CTRL + D", hl.dsp.exec_cmd(dictate .. " start"), { description = "Dictation: hold to talk" })
    hl.bind("CTRL + D", hl.dsp.exec_cmd(dictate .. " stop"), { release = true })
    -- Ask mode: hold CTRL + SHIFT + D, ask a question, release -> the answer is spoken (ask.py)
    hl.bind("CTRL + SHIFT + D", hl.dsp.exec_cmd(dictate .. " ask"), { description = "Voice question: hold to ask" })
    hl.bind("CTRL + SHIFT + D", hl.dsp.exec_cmd(dictate .. " stop"), { release = true })
    -- Ctrl+Shift+A: accept the auto Slack status proposal (or send a waiting message); otherwise the app gets the key
    hl.bind("CTRL + SHIFT + A", hl.dsp.exec_cmd(dictate .. " accept"), { description = "Assistant: accept / send" })
    -- the daemon also watches the physical D key and stops when it is let go (even if Ctrl went up first)
end
