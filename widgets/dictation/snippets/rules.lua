-- Voice assistant windows (custom/overlay/shell.qml): popup centered, code window top right
hl.window_rule({match = {class = "^(org.quickshell)$", title = "^(Claude · ).*$" },      float = true})
hl.window_rule({match = {class = "^(org.quickshell)$", title = "^(Claude · ).*$" },      size = {"(monitor_w*0.34)", "(monitor_h*0.6)"}})
hl.window_rule({match = {class = "^(org.quickshell)$", title = "^(Claude · ).*$" },      center = true})
hl.window_rule({match = {class = "^(org.quickshell)$", title = "^(Claude code · ).*$" }, float = true})
hl.window_rule({match = {class = "^(org.quickshell)$", title = "^(Claude code · ).*$" }, size = {"(monitor_w*0.36)", "(monitor_h*0.62)"}})
hl.window_rule({match = {class = "^(org.quickshell)$", title = "^(Claude code · ).*$" }, move = {"(monitor_w-window_w-24)", "64"}})
