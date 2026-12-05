extends Node

signal frame_received(event: String, payload: Dictionary)
signal connection_changed(connected: bool, message: String)

var socket := WebSocketPeer.new()
var server_url := ""
var player_token := ""
var last_sequence := 0
var epoch := ""
var retry_delay := 0.0
var retry_waiting := false

func _process(delta: float) -> void:
	socket.poll()
	match socket.get_ready_state():
		WebSocketPeer.STATE_OPEN:
			retry_delay = 0.0
			while socket.get_available_packet_count() > 0:
				_parse_packet(socket.get_packet().get_string_from_utf8())
		WebSocketPeer.STATE_CLOSED:
			if retry_waiting:
				retry_delay -= delta
				if retry_delay <= 0.0:
					retry_waiting = false
					_connect_socket()
			elif not server_url.is_empty():
				retry_waiting = true
				retry_delay = 3.0

func connect_to_game(url: String, token: String) -> void:
	server_url = url.trim_suffix("/")
	player_token = token
	last_sequence = 0
	epoch = ""
	retry_waiting = false
	_connect_socket()

func disconnect_game() -> void:
	# Выход: перестаём переподключаться и закрываем сокет.
	server_url = ""
	player_token = ""
	retry_waiting = false
	socket.close()

func _connect_socket() -> void:
	# Первый пакет init содержит всю историю чата и бывает больше 1 МБ,
	# а стандартный буфер Godot — 64 КБ: соединение молча рвалось. Даём 16 МБ.
	socket = WebSocketPeer.new()
	socket.inbound_buffer_size = 16 * 1024 * 1024
	socket.max_queued_packets = 4096
	var separator := "&" if server_url.contains("?") else "?"
	var url := "%s%stoken=%s&since=%d&epoch=%s" % [server_url, separator, player_token.uri_encode(), last_sequence, epoch.uri_encode()]
	var error := socket.connect_to_url(url)
	if error != OK:
		retry_waiting = true
		retry_delay = 3.0
		connection_changed.emit(false, "Ошибка подключения: %s" % error_string(error))
	else:
		connection_changed.emit(false, "Ожидаем соединение с сервером…")

func _parse_packet(packet: String) -> void:
	# На проводе сервер шлёт: "<seq> <событие>\n<JSON>".
	var newline := packet.find("\n")
	if newline < 0:
		return
	var header := packet.substr(0, newline).split(" ", false, 1)
	if header.size() != 2:
		return
	var sequence := int(header[0])
	var event := header[1]
	var json := JSON.new()
	if json.parse(packet.substr(newline + 1)) != OK:
		return
	if not json.data is Dictionary:
		return
	if sequence > last_sequence:
		last_sequence = sequence
	var payload: Dictionary = json.data
	if event == "hello":
		var new_epoch := str(payload.get("epoch", ""))
		if not epoch.is_empty() and epoch != new_epoch:
			last_sequence = 0
		epoch = new_epoch
		connection_changed.emit(true, "Соединение установлено")
	frame_received.emit(event, payload)
