extends Node3D

const HERO_SCENE := preload("res://scenes/hero_seat.tscn")
# Первый ряд — ближайшие к мастеру места друг напротив друга.
const ALL_PLAYER_SEATS := ["HostSeat", "PlayerSeat2", "PlayerSeat3", "PlayerSeat4"]
const LOGIN_FILE := "user://login.cfg"
# Для второго окна на одном компе: запуск с аргументом --profile=2 хранит вход отдельно.
var login_file: String = LOGIN_FILE
# Что я уже отправил мастеру в этом ходу (очищается, когда приходит новый ответ).
var my_actions: Array[String] = []
var active_token: String = ""
# --- Лаунчер: поиск игр в сети и запуск своего сервера ---
const DISCOVERY_PORT := 8766
var lan_socket: PacketPeerUDP = PacketPeerUDP.new()
var lan_games: Dictionary = {}
var lan_list: ItemList
var lan_label: Label
var local_label: Label
var local_list: ItemList
var host_check: HTTPRequest
var server_pid: int = -1
var host_attempts: int = 0

@onready var network: Node = $Network
@onready var address_field: LineEdit = $HUD/ConnectPanel/Fields/Address
@onready var token_field: LineEdit = $HUD/ConnectPanel/Fields/Token
@onready var name_field: LineEdit = $HUD/ConnectPanel/Fields/PlayerName
@onready var char_field: LineEdit = $HUD/ConnectPanel/Fields/CharName
@onready var join_request: HTTPRequest = $JoinRequest
@onready var api_request: HTTPRequest = $ApiRequest
@onready var reading_overlay: Control = $HUD/ReadingOverlay
@onready var reading_body: RichTextLabel = $HUD/ReadingOverlay/Page/PageLayout/BodyScroll/Body
@onready var reading_counter: Label = $HUD/ReadingOverlay/Page/PageLayout/ReaderBar/Counter
@onready var reading_step: Button = $HUD/ReadingOverlay/Page/PageLayout/ReaderBar/Step
@onready var reading_all: Button = $HUD/ReadingOverlay/Page/PageLayout/ReaderBar/All
@onready var reading_action: TextEdit = $HUD/ReadingOverlay/Page/PageLayout/ActionBar/Action
@onready var reading_send: Button = $HUD/ReadingOverlay/Page/PageLayout/ActionBar/Send
@onready var reading_ready: Button = $HUD/ReadingOverlay/Page/PageLayout/ActionBar/Ready
@onready var host_note: Label3D = $Table/HostParchment/HostParchmentText
@onready var reading_close: Button = $HUD/ReadingOverlay/Page/PageLayout/TopBar/Close
@onready var reading_previous: Button = $HUD/ReadingOverlay/Page/PageLayout/TopBar/Previous
@onready var reading_next_history: Button = $HUD/ReadingOverlay/Page/PageLayout/TopBar/NextHistory

@onready var status_label: Label = $HUD/ConnectPanel/Fields/Status
@onready var connect_button: Button = $HUD/ConnectPanel/Fields/ConnectButton
@onready var connect_panel: Control = $HUD/ConnectPanel
@onready var head: Node3D = $CameraRig/Head

var camera_yaw := 0.0
var camera_pitch := 0.0
var zoom_amount := 0.0
var chat_lines: Array[String] = []
var current_player_id := ""
var current_is_host := false
var api_host := ""
var api_token := ""
var latest_answer := ""
var answer_history: Array[Dictionary] = []
var answer_index := -1
var answer_paragraphs: Array[String] = []
var visible_paragraphs := 0
var answer_all := false
var connected_players: Array = []
var api_queue: Array[Dictionary] = []
var reader_enabled := true
var pending_reveal: Dictionary = {}

func _ready() -> void:
	connect_button.pressed.connect(_connect_to_server)
	network.frame_received.connect(_on_server_frame)
	network.connection_changed.connect(_on_connection_changed)
	join_request.request_completed.connect(_on_join_done)
	api_request.request_completed.connect(_on_api_done)
	reading_close.pressed.connect(_close_reading)
	reading_previous.pressed.connect(_show_previous_answer)
	reading_next_history.pressed.connect(_show_next_answer)
	reading_step.pressed.connect(_show_next_paragraph)
	reading_all.pressed.connect(_show_all_paragraphs)
	reading_send.pressed.connect(_send_action)
	reading_ready.pressed.connect(_toggle_ready)
	set_process_input(true)
	Input.mouse_mode = Input.MOUSE_MODE_VISIBLE
	for arg in OS.get_cmdline_user_args() + OS.get_cmdline_args():
		if str(arg).begins_with("--profile="):
			login_file = "user://login_%s.cfg" % str(arg).trim_prefix("--profile=")
	$HUD/CameraHint.text += " · C — лист · R — d20 · Q — пинг · 1-5 — жесты · M — фон · F10 — сменить игрока"
	_build_launcher()
	_build_decor()
	_build_hands()
	_build_dice_table()
	_build_sheet()
	_build_char_sheets()
	_build_ambience()
	reading_action.text_changed.connect(_on_action_typing)
	_load_saved_login()

func _host_address() -> String:
	# Принимаем «127.0.0.1:8765», «ws://…/ws» или «http://…» — оставляем только хост:порт.
	var a := address_field.text.strip_edges()
	for prefix in ["ws://", "wss://", "http://", "https://"]:
		a = a.trim_prefix(prefix)
	a = a.trim_suffix("/").trim_suffix("/ws").trim_suffix("/")
	if not a.contains(":"):
		a += ":8765"
	return a

func _connect_to_server() -> void:
	var host := _host_address()
	var token := token_field.text.strip_edges()
	if not token.is_empty():
		_start_game(host, token)
		return
	var player_name := name_field.text.strip_edges()
	if player_name.is_empty():
		status_label.text = "Впиши своё имя (или токен, если уже играл)"
		return
	# Новый игрок: регистрируемся через тот же /api/join, что и браузер.
	status_label.text = "Входим…"
	var body := JSON.stringify({"name": player_name, "char": char_field.text.strip_edges()})
	var err := join_request.request("http://%s/api/join" % host, ["Content-Type: application/json"], HTTPClient.METHOD_POST, body)
	if err != OK:
		status_label.text = "Не достучался до %s" % host

func _on_join_done(_result: int, code: int, _headers: PackedStringArray, body: PackedByteArray) -> void:
	var data: Variant = JSON.parse_string(body.get_string_from_utf8())
	if code == 200 and data is Dictionary and data.has("token"):
		_start_game(_host_address(), str(data["token"]))
	elif data is Dictionary and data.has("error"):
		status_label.text = str(data["error"])
	else:
		status_label.text = "Сервер не ответил (код %d). Проверь адрес и что игра запущена." % code

func _start_game(host: String, token: String) -> void:
	# Токен этого окна держим в памяти: файл входа может быть общим у двух окон на одном компе.
	active_token = token
	var cfg := ConfigFile.new()
	cfg.set_value("login", "host", host)
	cfg.set_value("login", "token", token)
	cfg.save(login_file)
	status_label.text = "Подключаемся…"
	network.connect_to_game("ws://%s/ws" % host, token)

func _load_saved_login() -> void:
	var cfg := ConfigFile.new()
	if cfg.load(login_file) != OK:
		return
	var host: String = str(cfg.get_value("login", "host", ""))
	var token: String = str(cfg.get_value("login", "token", ""))
	if not host.is_empty():
		address_field.text = host
	if not token.is_empty():
		token_field.text = token
		_start_game(host if not host.is_empty() else _host_address(), token)

func _on_connection_changed(connected: bool, message: String) -> void:
	status_label.text = message
	if connected:
		connect_panel.hide()
	else:
		connect_panel.show()

func _on_server_frame(event: String, payload: Dictionary) -> void:
	match event:
		"init":
			# Рассаживаем игроков по публичному снимку сервера.
			var state: Dictionary = payload.get("state", {})
			reader_enabled = bool(state.get("reader", true))
			connected_players = state.get("players", [])
			current_player_id = str(state.get("you", ""))
			# Сервер прямо говорит, хост ли мы (в списке players нас может ещё не быть — мы не «онлайн» до подписки).
			current_is_host = bool(state.get("is_host", false))
			_update_seats(connected_players, current_player_id)
			chat_lines.clear()
			for item in payload.get("messages", []):
				_add_chat_line(item)
			_update_chat_screen()
			var party: Dictionary = payload.get("party", {})
			party_members = party.get("members", [])
			if party.has("members"):
				_update_hero_names(party.get("members", []), connected_players, current_player_id)
			for message_variant in payload.get("messages", []):
				if message_variant is Dictionary and str(message_variant.get("kind", "")) == "gm":
					_record_answer(message_variant)
			if state.get("reveal") is Dictionary:
				_apply_server_reveal(state.get("reveal", {}))
			elif not answer_history.is_empty():
				answer_all = true
				visible_paragraphs = answer_paragraphs.size()
				_render_reading_text()
			# Сразу после входа показываем текст на ширме и листах.
			_update_host_note()
		"party":
			# Список отряда публичен, но не содержит сведений для мастера.
			var party: Dictionary = payload
			party_members = party.get("members", party_members)
			if sheet_panel != null and sheet_panel.visible:
				_render_sheet()
			if not party.is_empty():
				_update_hero_names(party.get("members", []), connected_players, current_player_id)
		"msg":
			dice_ready = true
			if str(payload.get("kind", "")) == "roll":
				_on_manual_roll(str(payload.get("text", "")))
			_add_chat_line(payload)
			_update_chat_screen()
			if str(payload.get("kind", "")) == "gm":
				_record_answer(payload)
				_update_host_note()
		"pose":
			pose_targets[str(payload.get("id", ""))] = float(payload.get("yaw", 0.0))
			pose_pitch[str(payload.get("id", ""))] = float(payload.get("pitch", 0.0))
		"fx":
			_on_fx(payload)
		"typing":
			typing_until[str(payload.get("from", ""))] = Time.get_ticks_msec() + 4000
		"reveal":
			dice_ready = true
			_apply_server_reveal(payload)
		"msg_update":
			var message: Dictionary = payload.get("message", {})
			var reveal_data: Dictionary = payload.get("reveal", {})
			if not message.is_empty():
				_record_answer(message)
			_apply_server_reveal(reveal_data)
		"state":
			var state_update: Dictionary = payload
			reader_enabled = bool(state_update.get("reader", reader_enabled))
			connected_players = state_update.get("players", connected_players)
			current_is_host = bool(state_update.get("is_host", current_is_host))
			# Кто-то вошёл/вышел — пересаживаем всех.
			_update_seats(connected_players, current_player_id)
			_update_reading_controls()
		"reset":
			chat_lines.clear()
			_update_chat_screen()
			answer_history.clear()
			answer_index = -1
			latest_answer = ""
			pending_reveal = {}
			_update_host_note()

func _update_seats(players: Array, my_id: String) -> void:
	# Хост садится во главе стола; остальные занимают места игроков.
	for child in $Seats/MasterSeat.get_children():
		child.queue_free()
	for player_variant in players:
		if player_variant is Dictionary and bool(player_variant.get("host", false)):
			_set_player_at_seat(player_variant, "MasterSeat")
	for child in $Seats.get_children():
		if child.name in ALL_PLAYER_SEATS:
			for old in child.get_children():
				old.queue_free()
	var seated_players: Array[Dictionary] = []
	for player_variant in players:
		if not player_variant is Dictionary or bool(player_variant.get("host", false)):
			continue
		var player: Dictionary = player_variant
		seated_players.append(player)
	var seats_for_players: Array[String] = _player_seat_order(seated_players.size())
	for index in range(seated_players.size()):
		_set_player_at_seat(seated_players[index], seats_for_players[index])
	if current_is_host:
		_move_camera_to_seat("MasterSeat")
	_update_dossiers()

func _player_seat_order(player_count: int) -> Array[String]:
	# Мастер — хост, поэтому игроков расставляем по длинным сторонам.
	if player_count <= 1:
		return ["HostSeat"]
	if player_count == 2:
		return ["HostSeat", "PlayerSeat3"]
	if player_count == 3:
		return ["HostSeat", "PlayerSeat3", "PlayerSeat2"]
	return ["HostSeat", "PlayerSeat3", "PlayerSeat2", "PlayerSeat4"]

func _set_player_at_seat(player: Dictionary, seat_name: String) -> void:
	var hero_name := str(player.get("char", "")).strip_edges()
	if hero_name.is_empty():
		hero_name = str(player.get("name", "Игрок"))
	var player_id := str(player.get("id", ""))
	_set_hero($Seats.get_node(seat_name), hero_name, player_id, str(player.get("look", "")))
	if player_id == current_player_id:
		_move_camera_to_seat(seat_name)

func _move_camera_to_seat(seat_name: String) -> void:
	# Камера этого клиента стоит у выбранного им (своего) места.
	var seat: Node3D = $Seats.get_node(seat_name)
	$CameraRig.position.x = seat.position.x
	$CameraRig.position.y = seat.position.y
	$CameraRig.position.z = seat.position.z
	$CameraRig.rotation.y = seat.rotation.y
	camera_yaw = 0.0
	head.rotation.y = 0.0

func _update_hero_names(_members: Array, players: Array, my_id: String) -> void:
	# Имена персонажей уже пришли в public state.players; скрытые записи не читаем.
	_update_seats(players, my_id)

func _set_hero(seat: Node3D, hero_name: String, player_id: String, look: String = "") -> void:
	for old in seat.get_children():
		old.free()
	var figure := HERO_SCENE.instantiate()
	figure.name = "Hero"
	figure.set_meta("player_id", player_id)
	figure.set_meta("hero_name", hero_name)
	seat.add_child(figure)
	figure.get_node("Name").text = hero_name
	var label: Label3D = figure.get_node("Name")
	label.position.y = 2.15
	_dress_figure(figure, hero_name, look)
	label.billboard = BaseMaterial3D.BILLBOARD_ENABLED
	label.pixel_size = 0.004
	label.font_size = 32
	label.outline_size = 10
	# Своё тело видно (смотришь вниз — сидишь на стуле), а голову, шлем и руки модели прячем:
	# камера стоит в голове, руки свои (тонкие, с жестами).
	if player_id == current_player_id and not player_id.is_empty():
		label.visible = false
		for mesh in figure.find_children("*", "MeshInstance3D", true, false):
			var part: MeshInstance3D = mesh
			var n: String = part.name.to_lower()
			if "head" in n or "helmet" in n or "hat" in n or "hood" in n or "arm" in n or "leg" in n:
				part.visible = false
			part.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_ON

func _add_chat_line(message: Dictionary) -> void:
	var author := str(message.get("author", "Мастер"))
	var body := str(message.get("text", ""))
	if body.is_empty():
		return
	chat_lines.append("%s: %s" % [author, body])
	while chat_lines.size() > 5:
		chat_lines.pop_front()

func _update_chat_screen() -> void:
	# События чата остаются в памяти для истории; внешний экран ширмы пустой.
	pass

func _logout() -> void:
	# Забываем сохранённый вход и показываем меню — можно войти другим игроком.
	DirAccess.remove_absolute(ProjectSettings.globalize_path(login_file))
	network.disconnect_game()
	active_token = ""
	token_field.text = ""
	if reading_overlay.visible:
		_close_reading()
	connect_panel.show()
	_refresh_local_players()
	status_label.text = "Вышел. Выбери игрока из списка или впиши имя нового."
	Input.mouse_mode = Input.MOUSE_MODE_VISIBLE

func _input(event: InputEvent) -> void:
	if event is InputEventKey and event.pressed and not event.echo:
		if sheet_panel != null and sheet_panel.visible:
			if event.keycode == KEY_ESCAPE or event.keycode == KEY_C:
				_close_sheet()
			get_viewport().set_input_as_handled()
			return
		if event.keycode == KEY_C and not reading_overlay.visible and not connect_panel.visible:
			_open_sheet(_my_hero_name(), true)
			get_viewport().set_input_as_handled()
			return
		if event.keycode == KEY_F10:
			_logout()
			get_viewport().set_input_as_handled()
			return
		if not reading_overlay.visible and not connect_panel.visible:
			if event.keycode == KEY_Q:
				var spot: Vector3 = _table_point_under_aim()
				if spot.y > 0.0:
					_send_api("fx", {"kind": "ping", "x": spot.x, "z": spot.z})
				get_viewport().set_input_as_handled()
				return
			if event.keycode == KEY_M and ambience_player != null:
				ambience_player.stream_paused = not ambience_player.stream_paused   # M — фон вкл/выкл
				get_viewport().set_input_as_handled()
				return
			var gesture_keys: Dictionary = {KEY_1: "wave", KEY_2: "cheer", KEY_3: "shrug", KEY_4: "knock", KEY_5: "finger"}
			if gesture_keys.has(event.keycode):
				_send_api("fx", {"kind": gesture_keys[event.keycode]})
				get_viewport().set_input_as_handled()
				return
		# R — бросить d20 самому (бросок делает сервер, число честное).
		if event.keycode == KEY_R and not reading_overlay.visible and not connect_panel.visible:
			# Не чаще раза в 3 секунды — иначе можно засыпать стол и чат.
			var now_ms: int = Time.get_ticks_msec()
			if now_ms - last_roll_ms >= 3000:
				last_roll_ms = now_ms
				_send_api("roll", {"dice": "d20"})
			get_viewport().set_input_as_handled()
			return
		if event.keycode == KEY_TAB:
			if reading_overlay.visible:
				_close_reading()
			else:
				_open_reading()
			get_viewport().set_input_as_handled()
			return
		if reading_overlay.visible:
			var focused_control: Control = get_viewport().gui_get_focus_owner()
			if event.keycode == KEY_ESCAPE:
				# Первый Esc — выйти из поля ввода, второй — закрыть лист.
				if focused_control == reading_action:
					reading_action.release_focus()
				else:
					_close_reading()
				get_viewport().set_input_as_handled()
			else:
				if focused_control != reading_action:
					# Кнопки не должны «ловить» пробел — листаем сами.
					if focused_control is Button and event.keycode == KEY_SPACE:
						focused_control.release_focus()
					if event.keycode == KEY_SPACE and current_is_host:
						_show_next_paragraph()
						get_viewport().set_input_as_handled()
					elif event.keycode == KEY_LEFT:
						_show_previous_answer()
						get_viewport().set_input_as_handled()
					elif event.keycode == KEY_RIGHT:
						_show_next_answer()
						get_viewport().set_input_as_handled()
			return
	if reading_overlay.visible:
		if event is InputEventMouseButton and event.pressed and event.button_index == MOUSE_BUTTON_LEFT:
			var page: Control = $HUD/ReadingOverlay/Page
			if not page.get_global_rect().has_point(event.position):
				_close_reading()
		return
	# Пока открыто меню входа — мышь целиком отдаём ему (иначе клик захватывал мышь и кнопка не жалась).
	if connect_panel.visible or (sheet_panel != null and sheet_panel.visible):
		return
	if event is InputEventKey and event.pressed and event.keycode == KEY_ESCAPE:
		Input.mouse_mode = Input.MOUSE_MODE_VISIBLE
	elif event is InputEventMouseButton and event.pressed:
		if event.button_index == MOUSE_BUTTON_LEFT and Input.mouse_mode == Input.MOUSE_MODE_VISIBLE:
			Input.mouse_mode = Input.MOUSE_MODE_CAPTURED
			# Этот клик только «взял» мышь — по листам и героям им не кликаем.
			return
		elif event.button_index == MOUSE_BUTTON_WHEEL_UP:
			zoom_amount = clampf(zoom_amount + 0.15, 0.0, 0.6)
		elif event.button_index == MOUSE_BUTTON_WHEEL_DOWN:
			zoom_amount = clampf(zoom_amount - 0.15, 0.0, 0.6)
	elif event is InputEventMouseMotion and Input.mouse_mode == Input.MOUSE_MODE_CAPTURED:
		camera_yaw = clampf(camera_yaw - event.relative.x * 0.003, deg_to_rad(-100), deg_to_rad(100))
		camera_pitch = clampf(camera_pitch - event.relative.y * 0.003, deg_to_rad(-65), deg_to_rad(35))
		head.rotation.y = clampf(camera_yaw, deg_to_rad(-100), deg_to_rad(100))  # поворот головы относительно места
		head.rotation.x = camera_pitch
	if event is InputEventMouseButton and event.pressed and event.button_index in [MOUSE_BUTTON_WHEEL_UP, MOUSE_BUTTON_WHEEL_DOWN]:
		head.position.z = -zoom_amount  # наклон к столу, место не сдвигается
	if event is InputEventMouseButton and event.pressed and event.button_index == MOUSE_BUTTON_LEFT and not reading_overlay.visible:
		if _clicked_char_sheet(event.position):
			_open_sheet(_my_hero_name(), true)
		elif _clicked_parchment(event.position):
			_open_reading()
		else:
			var clicked_hero: String = _clicked_figure(event.position)
			if not clicked_hero.is_empty() and Input.mouse_mode == Input.MOUSE_MODE_CAPTURED:
				_open_sheet(clicked_hero)

func _clicked_parchment(screen_position: Vector2) -> bool:
	# Проверяем луч мыши на плоскости стола и границы листов.
	var camera: Camera3D = $CameraRig/Head/Camera3D
	var ray_start: Vector3 = camera.project_ray_origin(screen_position)
	var ray_direction: Vector3 = camera.project_ray_normal(screen_position)
	if current_is_host and absf(ray_direction.z) > 0.001:
		var screen_distance: float = (-2.645 - ray_start.z) / ray_direction.z
		if screen_distance > 0.0:
			var screen_hit: Vector3 = ray_start + ray_direction * screen_distance
			if absf(screen_hit.x) <= 0.86 and screen_hit.y >= 1.04 and screen_hit.y <= 1.56:
				return true
	if absf(ray_direction.y) < 0.001:
		return false
	var distance: float = (1.05 - ray_start.y) / ray_direction.y
	if distance < 0.0:
		return false
	var hit: Vector3 = ray_start + ray_direction * distance
	var sheets: Array[Vector3] = [Vector3(-1.6, 0, -0.3), Vector3(-1.6, 0, 1.8), Vector3(1.6, 0, -0.3), Vector3(1.6, 0, 1.8)]
	for center in sheets:
		if absf(hit.x - center.x) <= 0.24 and absf(hit.z - center.z) <= 0.18:
			return true
	return false

func _record_answer(message: Dictionary) -> void:
	if str(message.get("kind", "")) != "gm":
		return
	var answer: Dictionary = {"id": int(message.get("id", -1)), "text": str(message.get("text", ""))}
	if answer["text"].is_empty():
		return
	if not answer_history.is_empty() and int(answer_history.back().get("id", -2)) == answer["id"]:
		answer_history[answer_history.size() - 1] = answer
	else:
		answer_history.append(answer)
		my_actions.clear()
	while answer_history.size() > 100:
		answer_history.pop_front()
	answer_index = answer_history.size() - 1
	latest_answer = str(answer["text"])
	answer_paragraphs = _split_paragraphs(latest_answer)
	visible_paragraphs = 0
	answer_all = false
	if not reader_enabled or answer_paragraphs.size() <= 1:
		answer_all = true
		visible_paragraphs = answer_paragraphs.size()
	_render_reading_text()
	_update_host_note()
	if not pending_reveal.is_empty() and int(pending_reveal.get("mid", -1)) == int(answer["id"]):
		var saved_reveal: Dictionary = pending_reveal
		pending_reveal = {}
		_apply_server_reveal(saved_reveal)

func _split_paragraphs(text: String) -> Array[String]:
	# Как в web/index.html: пустая строка разделяет абзацы.
	var result: Array[String] = []
	var regex := RegEx.new()
	regex.compile("\\n[ \\t]*\\n")
	var normalized: String = regex.sub(text.replace("\r\n", "\n"), "\n\n", true)
	var parts: PackedStringArray = normalized.split("\n\n", false)
	for raw_part in parts:
		var paragraph: String = raw_part.strip_edges()
		if not paragraph.is_empty():
			result.append(paragraph)
	return result

func _render_reading_text() -> void:
	if answer_index >= 0 and answer_index < answer_history.size():
		latest_answer = str(answer_history[answer_index].get("text", ""))
		answer_paragraphs = _split_paragraphs(latest_answer)
	var shown: int = answer_paragraphs.size() if answer_all else mini(visible_paragraphs, answer_paragraphs.size())
	var text: String = "\n\n".join(answer_paragraphs.slice(0, shown))
	reading_body.clear()
	if answer_history.is_empty():
		reading_body.append_text("[i]Мастер ещё ничего не написал. Опиши, что делает твой герой, и нажми «Готов».[/i]")
	else:
		reading_body.append_text(_format_answer(text))
	# Под ответом — мои действия в этом ходу (только на последнем ответе).
	if not my_actions.is_empty() and answer_index == answer_history.size() - 1:
		for act in my_actions:
			reading_body.append_text("\n\n[color=#1f4d2a][b]✍ Ты:[/b] %s[/color]" % act.replace("[", "[lb]"))
	var total: int = answer_paragraphs.size()
	reading_counter.text = "%d из %d" % [shown, total]
	reading_step.disabled = not current_is_host or shown >= total
	reading_all.disabled = not current_is_host or shown >= total
	reading_body.scroll_to_line(0)
	_update_reading_controls()
	_throw_new_dice(shown)

func _format_answer(text: String) -> String:
	# Сохраняем строки бросков, статус-блоки, заголовки и реплики мастера.
	var formatted: String = text
	formatted = formatted.replace("[", "[lb]").replace("]", "[rb]")
	var lines: PackedStringArray = formatted.split("\n", false)
	var output: Array[String] = []
	var status_block := false
	for line in lines:
		var trimmed: String = line.strip_edges()
		if trimmed.begins_with("📅"):
			status_block = true
		if trimmed.begins_with("🎲"):
			output.append("[color=#765324][b]%s[/b][/color]" % line)
		elif status_block:
			output.append("[color=#57432b]%s[/color]" % line)
		elif trimmed.begins_with("—"):
			output.append("[i]%s[/i]" % line)
		else:
			output.append(line)
	return "\n".join(output)

func _open_reading() -> void:
	_sfx("paper")
	# Открываем даже в новом мире без ответов — чтобы можно было написать первое действие.
	reading_overlay.show()
	Input.mouse_mode = Input.MOUSE_MODE_VISIBLE
	if answer_index < 0:
		answer_index = answer_history.size() - 1
		visible_paragraphs = 0
		answer_all = false
	_render_reading_text()
	# Фокус НЕ в поле ввода: иначе пробел печатается, а не листает. В поле — кликом мыши.
	var focus_owner: Control = get_viewport().gui_get_focus_owner()
	if focus_owner != null:
		focus_owner.release_focus()

func _close_reading() -> void:
	reading_overlay.hide()
	Input.mouse_mode = Input.MOUSE_MODE_CAPTURED

func _show_previous_answer() -> void:
	if answer_index > 0:
		answer_index -= 1
		visible_paragraphs = answer_paragraphs.size()
		answer_all = true
		_render_reading_text()

func _show_next_answer() -> void:
	if answer_index >= 0 and answer_index < answer_history.size() - 1:
		answer_index += 1
		visible_paragraphs = answer_paragraphs.size()
		answer_all = true
		_render_reading_text()

func _show_next_paragraph() -> void:
	if not current_is_host or answer_index < 0:
		return
	if visible_paragraphs < answer_paragraphs.size():
		visible_paragraphs += 1
		answer_all = visible_paragraphs >= answer_paragraphs.size()
		_render_reading_text()
		_send_api("reveal", {"mid": int(answer_history[answer_index].get("id", -1)), "n": -1 if answer_all else visible_paragraphs})

func _show_all_paragraphs() -> void:
	if not current_is_host or answer_index < 0:
		return
	answer_all = true
	visible_paragraphs = answer_paragraphs.size()
	_render_reading_text()
	_send_api("reveal", {"mid": int(answer_history[answer_index].get("id", -1)), "n": -1})

func _apply_server_reveal(reveal_data: Dictionary) -> void:
	if reveal_data.is_empty():
		return
	if answer_index < 0:
		pending_reveal = reveal_data.duplicate()
		return
	var current_id: int = int(answer_history[answer_index].get("id", -1))
	if int(reveal_data.get("mid", -2)) != current_id:
		pending_reveal = reveal_data.duplicate()
		return
	var reveal_n: int = int(reveal_data.get("n", 0))
	answer_all = reveal_n < 0 or reveal_n >= answer_paragraphs.size()
	visible_paragraphs = answer_paragraphs.size() if answer_all else maxi(0, reveal_n)
	_render_reading_text()
	_update_host_note()

func _update_host_note() -> void:
	var note_text: String = ""
	if not latest_answer.is_empty():
		var parts: Array[String] = _split_paragraphs(latest_answer)
		var shown: int = parts.size() if answer_all else mini(visible_paragraphs, parts.size())
		var limit: int = mini(shown, 4)
		note_text = "\n\n".join(parts.slice(0, limit))
	# На ширме видит текст только хост; наружная поверхность остаётся чистой.
	# На ширме — крупно только текущий открытый абзац (листает пробелом хост).
	var current_paragraph: String = ""
	if not latest_answer.is_empty():
		var all_parts: Array[String] = _split_paragraphs(latest_answer)
		var open_count: int = all_parts.size() if answer_all else mini(visible_paragraphs, all_parts.size())
		if open_count > 0:
			current_paragraph = all_parts[open_count - 1]
	if current_paragraph.is_empty() and not latest_answer.is_empty():
		current_paragraph = "Ответ мастера готов.\nПробел — открыть первый абзац."
	host_note.text = current_paragraph if current_is_host else ""
	var parchment_labels: Array[String] = ["HostAnswer", "LeftNearAnswer", "LeftFarAnswer", "RightNearAnswer", "RightFarAnswer"]
	for label_name in parchment_labels:
		var label: Label3D = _parchment_label(label_name)
		if label_name == "HostAnswer":
			label.text = note_text if current_is_host else ""
		else:
			# На бумаге помещается ~12 строк: только текущий абзац, обрезанный, + коротко свои действия.
			var player_paragraph: String = current_paragraph
			if player_paragraph.begins_with("Ответ мастера готов"):
				player_paragraph = "Мастер вот-вот начнёт читать…"
			var sheet_text: String = _short(player_paragraph, 170)
			for act in my_actions:
				sheet_text += "\n✍ " + _short(act, 50)
			label.text = sheet_text if not current_is_host else ""

func _short(text: String, limit: int) -> String:
	return text if text.length() <= limit else text.substr(0, limit).strip_edges() + "…"

func _parchment_label(label_name: String) -> Label3D:
	for parchment in $Parchments.get_children():
		var label: Node = parchment.get_node_or_null(label_name)
		if label is Label3D:
			return label
	return host_note

func _update_reading_controls() -> void:
	if not reading_overlay.visible:
		return
	var ready_state := false
	for player_variant in connected_players:
		if player_variant is Dictionary and str(player_variant.get("id", "")) == current_player_id:
			ready_state = bool(player_variant.get("ready", false))
	reading_ready.text = "Не готов" if ready_state else "Готов"
	reading_step.visible = current_is_host
	reading_all.visible = current_is_host
	reading_counter.visible = current_is_host

func _send_action() -> void:
	var action_text: String = reading_action.text.strip_edges()
	if action_text.is_empty():
		return
	_send_api("act", {"text": action_text})
	reading_action.clear()
	my_actions.append(action_text)
	_render_reading_text()
	_update_host_note()

func _toggle_ready() -> void:
	var currently_ready := false
	for player_variant in connected_players:
		if player_variant is Dictionary and str(player_variant.get("id", "")) == current_player_id:
			currently_ready = bool(player_variant.get("ready", false))
			break
	var action_text: String = reading_action.text.strip_edges()
	if not currently_ready and not action_text.is_empty():
		_send_api("act", {"text": action_text})
		reading_action.clear()
		my_actions.append(action_text)
		_render_reading_text()
		_update_host_note()
	_send_api("ready", {"on": not currently_ready})

func _send_api(route: String, data: Dictionary) -> void:
	api_host = _host_address()
	api_token = active_token
	if api_token.is_empty():
		return
	var payload: Dictionary = data.duplicate()
	payload["token"] = api_token
	api_queue.append({"route": route, "payload": payload})
	_start_next_api_request()

func _start_next_api_request() -> void:
	if api_queue.is_empty() or api_request.get_http_client_status() != HTTPClient.STATUS_DISCONNECTED:
		return
	var request_data: Dictionary = api_queue.pop_front()
	var route: String = str(request_data.get("route", ""))
	var payload: Dictionary = request_data.get("payload", {})
	var headers := PackedStringArray(["Content-Type: application/json"])
	var error: Error = api_request.request("http://%s/api/%s" % [api_host, route], headers, HTTPClient.METHOD_POST, JSON.stringify(payload))
	if error != OK:
		reading_counter.text = "Ошибка запроса"
		_start_next_api_request()

func _on_api_done(_result: int, response_code: int, _headers: PackedStringArray, body: PackedByteArray) -> void:
	var response_text: String = body.get_string_from_utf8()
	if response_code < 200 or response_code >= 300:
		reading_counter.text = "Ошибка сервера: %s" % response_text
		# Показываем ошибку и сверху экрана — её видно из любого окна (лист, стол).
		if roll_banner != null:
			roll_banner.text = "⚠ Сервер ответил ошибкой (%d): %s" % [response_code, response_text.left(160)]
			roll_banner.visible = true
			roll_banner_time = 8.0
	_start_next_api_request()


# ================= ЛАУНЧЕР =================

func _build_launcher() -> void:
	# Достраиваем меню входа: «Создать игру» + список игр, найденных в сети.
	var fields: VBoxContainer = $HUD/ConnectPanel/Fields
	var host_button: Button = Button.new()
	host_button.text = "🎲 Создать игру (я хост, сервер на этом компе)"
	host_button.pressed.connect(_host_game)
	fields.add_child(host_button)
	fields.move_child(host_button, 1)
	lan_label = Label.new()
	lan_label.text = "Игры в сети — кликни, чтобы выбрать:"
	fields.add_child(lan_label)
	fields.move_child(lan_label, 2)
	lan_list = ItemList.new()
	lan_list.custom_minimum_size = Vector2(0, 90)
	lan_list.item_selected.connect(_on_lan_selected)
	fields.add_child(lan_list)
	fields.move_child(lan_list, 3)
	var panel: Control = $HUD/ConnectPanel
	panel.offset_right = 520.0
	panel.offset_bottom = 520.0
	# Хост на этом компе: войти любым уже созданным игроком одним кликом (токены лежат в data/players.json).
	local_label = Label.new()
	local_label.text = "Игроки на этом компе — кликни, чтобы войти:"
	fields.add_child(local_label)
	fields.move_child(local_label, 4)
	local_list = ItemList.new()
	local_list.custom_minimum_size = Vector2(0, 110)
	local_list.item_selected.connect(_on_local_player_selected)
	fields.add_child(local_list)
	fields.move_child(local_list, 5)
	_refresh_local_players()
	panel.offset_bottom = 680.0
	host_check = HTTPRequest.new()
	host_check.timeout = 2.0
	add_child(host_check)
	host_check.request_completed.connect(_on_host_check_done)
	# Хост сам рассылает «здесь игра» на порт 8766 (dndapp/discovery.py) — слушаем.
	if lan_socket.bind(DISCOVERY_PORT) != OK:
		lan_label.text = "Автопоиск недоступен (порт 8766 занят) — впиши адрес руками"

func _process(delta: float) -> void:
	_update_hands(delta)
	_update_poses(delta)
	_update_indicators(delta)
	if roll_banner != null and roll_banner.visible:
		roll_banner_time -= delta
		if roll_banner_time <= 0.0:
			roll_banner.visible = false
	if not lan_socket.is_bound():
		return
	var changed: bool = false
	while lan_socket.get_available_packet_count() > 0:
		var raw: String = lan_socket.get_packet().get_string_from_utf8()
		var ip: String = lan_socket.get_packet_ip()
		var info: Variant = JSON.parse_string(raw)
		if info is Dictionary and str(info.get("app", "")) == "dnd-clode":
			var key: String = "%s:%d" % [ip, int(info.get("port", 8765))]
			if not lan_games.has(key):
				changed = true
			lan_games[key] = {"info": info, "ts": Time.get_ticks_msec()}
	var now: int = Time.get_ticks_msec()
	for key in lan_games.keys():
		if now - int(lan_games[key]["ts"]) > 7000:
			lan_games.erase(key)
			changed = true
	if changed:
		_refresh_lan_list()

func _refresh_lan_list() -> void:
	lan_list.clear()
	for key in lan_games.keys():
		var info: Dictionary = lan_games[key]["info"]
		var line: String = "%s — хост %s — игроков %s   (%s)" % [str(info.get("campaign", "?")), str(info.get("host", "?")), str(info.get("players", "?")), str(key)]
		var index: int = lan_list.add_item(line)
		lan_list.set_item_metadata(index, str(key))

func _on_lan_selected(index: int) -> void:
	address_field.text = str(lan_list.get_item_metadata(index))
	status_label.text = "Игра выбрана. Впиши имя и героя (или токен) и жми «Войти»."

func _project_root() -> String:
	# client3d лежит внутри папки игры — сервер и data/ на уровень выше.
	return ProjectSettings.globalize_path("res://").path_join("..").simplify_path()

func _host_game() -> void:
	address_field.text = "127.0.0.1:8765"
	host_attempts = 0
	status_label.text = "Проверяю, запущен ли сервер…"
	host_check.request("http://127.0.0.1:8765/version")

func _on_host_check_done(_result: int, code: int, _headers: PackedStringArray, _body: PackedByteArray) -> void:
	if code == 200:
		_host_login()
		return
	if host_attempts == 0:
		if not _start_server():
			status_label.text = "Не смог запустить сервер. Запусти DnD.exe вручную и нажми ещё раз."
			return
	host_attempts += 1
	if host_attempts > 20:
		status_label.text = "Сервер не поднялся за 40 секунд. Запусти DnD.exe вручную."
		return
	status_label.text = "Запускаю сервер… (%d)" % host_attempts
	get_tree().create_timer(2.0).timeout.connect(func() -> void: host_check.request("http://127.0.0.1:8765/version"))

func _start_server() -> bool:
	# Свежий код из исходников (без консоли); если .venv нет — собранный DnD.exe.
	var root: String = _project_root()
	var pythonw: String = root.path_join(".venv/Scripts/pythonw.exe")
	if FileAccess.file_exists(pythonw):
		server_pid = OS.create_process(pythonw, [root.path_join("app.py"), "--server"])
	else:
		var exe: String = root.path_join("dist/DnD/DnD.exe")
		if not FileAccess.file_exists(exe):
			return false
		server_pid = OS.create_process(exe, ["--server"])
	return server_pid > 0

func _host_login() -> void:
	# Хост на этом же компе: берём его токен прямо из data/players.json — вводить ничего не надо.
	var file: FileAccess = FileAccess.open(_project_root().path_join("data/players.json"), FileAccess.READ)
	if file == null:
		status_label.text = "Сервер есть, но не нашёл data/players.json. Впиши имя и нажми «Войти»."
		return
	var data: Variant = JSON.parse_string(file.get_as_text())
	if data is Dictionary:
		for token_key in data.keys():
			var player: Variant = data[token_key]
			if player is Dictionary and bool(player.get("host", false)):
				_start_game("127.0.0.1:8765", str(token_key))
				return
	status_label.text = "Хост ещё не создан. Зайди один раз через DnD.exe как хост."

func _notification(what: int) -> void:
	# Закрыли игру — гасим сервер, если запускали его сами.
	if what == NOTIFICATION_WM_CLOSE_REQUEST and server_pid > 0:
		OS.kill(server_pid)


# ================= ОФОРМЛЕНИЕ (KayKit, CC0) =================

const DUNGEON := "res://assets/kaykit/dungeon/"
# Поворот модели стула относительно места (подобран на глаз: если стул боком — поменять на -90.0).
const CHAIR_TURN := -90.0
# На сколько метров отодвинуть стул от стола под сидящего персонажа.
const CHAIR_BACK := 0.45
const CHARS := "res://assets/kaykit/characters/"
const CHARACTER_MODELS: Array[String] = ["Knight", "Mage", "Rogue_Hooded", "Barbarian", "Rogue"]

func _spawn(file: String, pos: Vector3, rot_y_deg: float = 0.0, scale_v: Vector3 = Vector3.ONE, parent: Node3D = null) -> Node3D:
	# Ставим модель из пака; если файла нет — молча пропускаем (игра не падает).
	if not ResourceLoader.exists(file):
		return null
	var scene: PackedScene = load(file)
	var node: Node3D = scene.instantiate()
	node.position = pos
	node.rotation_degrees.y = rot_y_deg
	node.scale = scale_v
	(parent if parent != null else $Decor as Node3D).add_child(node)
	return node

func _build_decor() -> void:
	var decor: Node3D = Node3D.new()
	decor.name = "Decor"
	add_child(decor)
	# Если моделей нет (пак не скопирован) — остаётся старая коробка.
	if not ResourceLoader.exists(DUNGEON + "table_long.gltf.glb"):
		return
	for child in $Room.get_children():
		if child is MeshInstance3D:
			child.visible = false
	$Table/Top.visible = false
	$Table/Pedestal.visible = false
	# Пол 12×12 из досок 4×4.
	for ix in [-4, 0, 4]:
		for iz in [-4, 0, 4]:
			_spawn(DUNGEON + "floor_tile_large.gltf.glb", Vector3(ix, 0, iz))
	# Стены: задняя за мастером, боковые, передняя.
	for ix in [-4, 0, 4]:
		_spawn(DUNGEON + ("wall_window_closed.gltf.glb" if ix == 0 else "wall.gltf.glb"), Vector3(ix, 0, -6.0))
		_spawn(DUNGEON + "wall.gltf.glb", Vector3(ix, 0, 6.0), 180.0)
	for iz in [-4, 0, 4]:
		_spawn(DUNGEON + "wall.gltf.glb", Vector3(-6.0, 0, iz), 90.0)
		_spawn(DUNGEON + "wall.gltf.glb", Vector3(6.0, 0, iz), -90.0)
	# Стол: длинный стол пака растянут под наш (3.6 × 6, высота 1.04).
	_spawn(DUNGEON + "table_long.gltf.glb", Vector3(0, 0, 0), 0.0, Vector3(1.8, 1.04, 1.5))
	# Стулья у каждого места (спинкой от стола).
	for seat in $Seats.get_children():
		var s: Node3D = seat
		# Сидящая анимация сдвигает персонажа назад — двигаем стул под него (от стола).
		var back: Vector3 = s.transform.basis.z.normalized() * CHAIR_BACK
		_spawn(DUNGEON + "chair.gltf.glb", s.position + back, s.rotation_degrees.y + CHAIR_TURN)
	# Свечи — по краям стола, чтобы не загораживать игроков напротив; у каждой свой огонёк.
	for candle_pos in [Vector3(-1.45, 1.04, -2.75), Vector3(1.45, 1.04, -2.75), Vector3(-1.45, 1.04, 2.8), Vector3(1.45, 1.04, 2.8)]:
		_spawn(DUNGEON + "candle_lit.gltf.glb", candle_pos, 0.0, Vector3(0.35, 0.35, 0.35))
		var flame: OmniLight3D = OmniLight3D.new()
		flame.light_color = Color(1.0, 0.7, 0.35)
		flame.light_energy = 0.8
		flame.omni_range = 2.5
		flame.position = candle_pos + Vector3(0, 0.45, 0)
		decor.add_child(flame)
	_spawn(DUNGEON + "plate_food_A.gltf.glb", Vector3(0, 1.04, 2.5), 0.0, Vector3(0.6, 0.6, 0.6))
	_spawn(DUNGEON + "barrel_large.gltf.glb", Vector3(-4.6, 0, -4.6), 0.0, Vector3(0.6, 0.6, 0.6))
	_spawn(DUNGEON + "keg_decorated.gltf.glb", Vector3(4.6, 0, -4.6), 0.0, Vector3(0.6, 0.6, 0.6))
	_spawn(DUNGEON + "crates_stacked.gltf.glb", Vector3(4.5, 0, 4.5), 30.0, Vector3(0.7, 0.7, 0.7))
	_spawn(DUNGEON + "shelves.gltf.glb", Vector3(-3.0, 0, -5.4), 0.0)
	_spawn(DUNGEON + "banner_red.gltf.glb", Vector3(3.0, 1.0, -5.45), 0.0)
	# Факелы на боковых стенах + тёплый свет от них.
	for tz in [-2.5, 2.5]:
		for side in [-1, 1]:
			var torch_pos: Vector3 = Vector3(5.45 * side, 1.9, tz)
			_spawn(DUNGEON + "torch_mounted.gltf.glb", torch_pos, -90.0 * side)
			var light: OmniLight3D = OmniLight3D.new()
			light.light_color = Color(1.0, 0.62, 0.3)
			light.light_energy = 1.6
			light.omni_range = 6.0
			light.position = torch_pos + Vector3(-0.5 * side, 0.6, 0)
			decor.add_child(light)

func _dress_figure(figure: Node3D, hero_name: String, look: String = "") -> void:
	# Вместо капсулы — сидящий персонаж KayKit. Облик — выбранный игроком (look с сервера), иначе по имени.
	var capsule: Node = figure.get_node_or_null("Capsule")
	var model_name: String = look if look in CHARACTER_MODELS else CHARACTER_MODELS[absi(hero_name.hash()) % CHARACTER_MODELS.size()]
	var path: String = CHARS + model_name + ".glb"
	if not ResourceLoader.exists(path):
		return
	if capsule is Node3D:
		(capsule as Node3D).visible = false
	var scene: PackedScene = load(path)
	var body: Node3D = scene.instantiate()
	body.name = "Body"
	body.rotation_degrees.y = 180.0  # модель смотрит в +Z, а место — в −Z (к столу)
	figure.add_child(body)
	# Оружие и щиты за столом не нужны — оставляем только части тела класса.
	var prefix: String = model_name.split("_")[0]
	for mesh in body.find_children("*", "MeshInstance3D", true, false):
		var m: MeshInstance3D = mesh
		m.visible = m.name.begins_with(prefix)
	var players: Array[Node] = body.find_children("*", "AnimationPlayer", true, false)
	if not players.is_empty():
		var anim: AnimationPlayer = players[0]
		if anim.has_animation("Sit_Chair_Idle"):
			anim.play("Sit_Chair_Idle")
	if str(figure.get_meta("player_id", "")) == current_player_id and not current_player_id.is_empty():
		_build_model_arms(scene, prefix)


# ================= СВОИ РУКИ =================
# Руки от первого лица: плечо → локоть → кисть (двухзвенный IK), кисть с пальцами.
# Правая тянется туда, куда наведена мышь (на стол), левая лежит на столе. Жесты 1–4 играются своими руками.

const SHOULDER_R := Vector3(0.2, 1.38, -0.02)
const SHOULDER_L := Vector3(-0.2, 1.38, -0.02)
const HAND_REST_R := Vector3(0.22, 1.12, -0.42)
const HAND_REST_L := Vector3(-0.22, 1.12, -0.40)
const UPPER_LEN := 0.40
const FORE_LEN := 0.40
const HAND_REACH := 0.78
const TABLE_Y := 1.09
const ARM_LOOKS: Dictionary = {
	"Knight": {"sleeve": Color(0.55, 0.57, 0.62), "cuff": Color(0.36, 0.38, 0.43), "metal": 0.8},
	"Mage": {"sleeve": Color(0.2, 0.24, 0.55), "cuff": Color(0.78, 0.66, 0.3), "metal": 0.0},
	"Rogue_Hooded": {"sleeve": Color(0.16, 0.22, 0.18), "cuff": Color(0.12, 0.1, 0.09), "metal": 0.0},
	"Rogue": {"sleeve": Color(0.3, 0.2, 0.13), "cuff": Color(0.16, 0.11, 0.08), "metal": 0.0},
	"Barbarian": {"sleeve": Color(0.87, 0.67, 0.52), "cuff": Color(0.36, 0.22, 0.12), "metal": 0.0},
}

class FpArm:
	var side: float = 1.0
	var shoulder: Vector3
	var target: Vector3
	var upper: MeshInstance3D
	var fore: MeshInstance3D
	var elbow: MeshInstance3D
	var cuff: MeshInstance3D
	var hand: Node3D
	var fingers: Array[Node3D] = []
	var curl: float = 0.25
	var palm: String = "down"
	var yaw: float = 0.0
	var yaw_face: float = 0.0
	var straight: int = -1   # этот палец не сгибается (для 🖕 — средний)
	var elbow_pos: Vector3
	var wrist_pos: Vector3
	var hand_fwd: Vector3 = Vector3.FORWARD
	var upper_len: float = 0.4
	var fore_len: float = 0.4
	var bones: Array[int] = []   # upperarm, lowerarm, hand в скелете модели (пусто — рисуем свои капсулы)

var arm_r: FpArm
var arm_l: FpArm
var hand_r: Node3D   # точка правой кисти — для кубиков
var sleeve_mat: StandardMaterial3D
var cuff_mat: StandardMaterial3D
var skin_mat: StandardMaterial3D
var fp_gesture: String = ""
var fp_gesture_t: float = 0.0
const FP_GESTURE_LEN: Dictionary = {"wave": 1.6, "cheer": 1.4, "shrug": 1.2, "knock": 1.0, "finger": 1.8}

func _capsule(radius: float, height: float, mat: Material) -> MeshInstance3D:
	var mesh: CapsuleMesh = CapsuleMesh.new()
	mesh.radius = radius
	mesh.height = maxf(height, radius * 2.0 + 0.001)
	var node: MeshInstance3D = MeshInstance3D.new()
	node.mesh = mesh
	node.material_override = mat
	node.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	return node

func _build_hands() -> void:
	skin_mat = StandardMaterial3D.new()
	skin_mat.albedo_color = Color(0.87, 0.67, 0.52)
	skin_mat.roughness = 0.7
	sleeve_mat = StandardMaterial3D.new()
	cuff_mat = StandardMaterial3D.new()
	_apply_hand_look("")
	arm_r = _build_arm(1.0, SHOULDER_R, HAND_REST_R)
	arm_l = _build_arm(-1.0, SHOULDER_L, HAND_REST_L)
	hand_r = arm_r.hand

func _build_arm(side: float, shoulder: Vector3, rest: Vector3) -> FpArm:
	var arm: FpArm = FpArm.new()
	arm.side = side
	arm.shoulder = shoulder
	arm.target = rest
	arm.upper = _capsule(0.052, UPPER_LEN + 0.06, sleeve_mat)
	arm.fore = _capsule(0.045, FORE_LEN + 0.04, sleeve_mat)
	arm.elbow = _capsule(0.046, 0.092, sleeve_mat)
	arm.cuff = _capsule(0.05, 0.11, cuff_mat)
	for part in [arm.upper, arm.fore, arm.elbow, arm.cuff]:
		$CameraRig.add_child(part)
	arm.hand = Node3D.new()
	$CameraRig.add_child(arm.hand)
	# Ладонь: пальцы вдоль -Z, ладонь смотрит вниз (-Y).
	var palm_mesh: BoxMesh = BoxMesh.new()
	palm_mesh.size = Vector3(0.085, 0.028, 0.09)
	var palm: MeshInstance3D = MeshInstance3D.new()
	palm.mesh = palm_mesh
	palm.material_override = skin_mat
	palm.position = Vector3(0, 0, -0.04)
	palm.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	arm.hand.add_child(palm)
	var lengths: Array[float] = [0.06, 0.07, 0.065, 0.05]
	for i in range(4):
		var root: Node3D = Node3D.new()
		root.position = Vector3((-0.03 + i * 0.02) * side, 0.0, -0.085)
		arm.hand.add_child(root)
		var finger: MeshInstance3D = _capsule(0.01, lengths[i], skin_mat)
		finger.rotation.x = deg_to_rad(90)
		finger.position = Vector3(0, 0, -lengths[i] / 2.0)
		root.add_child(finger)
		arm.fingers.append(root)
	var thumb_root: Node3D = Node3D.new()
	thumb_root.position = Vector3(-0.045 * side, -0.005, -0.03)
	thumb_root.rotation = Vector3(0, deg_to_rad(40) * side, 0)
	arm.hand.add_child(thumb_root)
	var thumb: MeshInstance3D = _capsule(0.012, 0.055, skin_mat)
	thumb.rotation.x = deg_to_rad(90)
	thumb.position = Vector3(0, 0, -0.027)
	thumb_root.add_child(thumb)
	arm.fingers.append(thumb_root)
	return arm

func _apply_hand_look(look: String) -> void:
	# Рукава под облик персонажа; у варвара голые руки и кожаный наруч.
	var style: Dictionary = ARM_LOOKS.get(look, ARM_LOOKS["Rogue"])
	sleeve_mat.albedo_color = style["sleeve"]
	sleeve_mat.metallic = float(style["metal"])
	sleeve_mat.roughness = 0.45 if float(style["metal"]) > 0.0 else 0.85
	cuff_mat.albedo_color = style["cuff"]
	cuff_mat.metallic = float(style["metal"])

func _hand_target() -> Vector3:
	# Куда тянется правая рука: точка на столе под курсором (или под центром экрана, если мышь захвачена).
	if reading_overlay.visible or connect_panel.visible:
		return HAND_REST_R
	var camera: Camera3D = $CameraRig/Head/Camera3D
	var screen_point: Vector2 = get_viewport().get_mouse_position()
	if Input.mouse_mode == Input.MOUSE_MODE_CAPTURED:
		screen_point = get_viewport().get_visible_rect().size / 2.0
	var origin: Vector3 = camera.project_ray_origin(screen_point)
	var direction: Vector3 = camera.project_ray_normal(screen_point)
	if direction.y > -0.05:
		return HAND_REST_R
	var distance: float = (TABLE_Y + 0.03 - origin.y) / direction.y
	var hit_local: Vector3 = $CameraRig.to_local(origin + direction * distance)
	var reach: Vector3 = hit_local - arm_r.shoulder
	if reach.length() > HAND_REACH * 1.8:
		return HAND_REST_R
	if reach.length() > HAND_REACH:
		reach = reach.normalized() * HAND_REACH
	var point: Vector3 = arm_r.shoulder + reach
	point.y = maxf(point.y, TABLE_Y + 0.03)   # кисть ложится на стол, а не проваливается
	return point

var gesture_yaw: float = 0.0

func play_fp_gesture(kind: String) -> void:
	if FP_GESTURE_LEN.has(kind):
		fp_gesture = kind
		fp_gesture_t = 0.0
		gesture_yaw = ($CameraRig/Head as Node3D).rotation.y   # жест — туда, куда смотришь

func _gesture_pose(t: float) -> Dictionary:
	# Цели кистей и форма ладоней на момент t жеста (координаты CameraRig).
	var k: float = clampf(t / float(FP_GESTURE_LEN[fp_gesture]), 0.0, 1.0)
	var up: float = sin(k * PI)   # подъём и опускание
	var pose: Dictionary = {"r": HAND_REST_R, "l": HAND_REST_L, "rp": "down", "lp": "down", "rc": 0.25, "lc": 0.25}
	match fp_gesture:
		"wave":
			pose["r"] = HAND_REST_R.lerp(Vector3(0.32 + sin(t * 14.0) * 0.07 * up, 1.62, -0.42), up)
			pose["rp"] = "out"
			pose["rc"] = 0.0
		"cheer":
			pose["r"] = HAND_REST_R.lerp(Vector3(0.3, 1.95 + sin(t * 10.0) * 0.04, -0.3), up)
			pose["l"] = HAND_REST_L.lerp(Vector3(-0.3, 1.95 + cos(t * 10.0) * 0.04, -0.3), up)
			pose["rp"] = "out"
			pose["lp"] = "out"
			pose["rc"] = 0.9
			pose["lc"] = 0.9
		"shrug":
			pose["r"] = HAND_REST_R.lerp(Vector3(0.42, 1.25, -0.38), up)
			pose["l"] = HAND_REST_L.lerp(Vector3(-0.42, 1.25, -0.38), up)
			pose["rp"] = "up"
			pose["lp"] = "up"
			pose["rc"] = 0.1
			pose["lc"] = 0.1
		"finger":
			pose["r"] = HAND_REST_R.lerp(Vector3(0.18, 1.58, -0.5), up)
			pose["rp"] = "back"
			pose["rc"] = 1.0
			pose["rs"] = 1
		"knock":
			var tap: float = absf(sin(k * PI * 3.0))
			pose["r"] = Vector3(0.12, TABLE_Y + 0.05 + tap * 0.16, -0.5)
			pose["rc"] = 1.0
	return pose

func _update_hands(delta: float) -> void:
	if arm_r == null:
		return
	var weight: float = minf(1.0, delta * 12.0)
	# Плечи и руки в покое поворачиваются вместе с головой — иначе, отвернувшись, видишь руку сбоку.
	var head_yaw: float = ($CameraRig/Head as Node3D).rotation.y
	var face: Basis = Basis(Vector3.UP, head_yaw)
	arm_r.yaw_face = head_yaw
	arm_l.yaw_face = head_yaw
	arm_r.shoulder = face * SHOULDER_R
	arm_l.shoulder = face * SHOULDER_L
	var right: Vector3 = _hand_target()
	if right == HAND_REST_R:
		right = face * HAND_REST_R
	var left: Vector3 = face * HAND_REST_L
	var right_palm: String = "down"
	var left_palm: String = "down"
	var right_curl: float = 0.25
	var left_curl: float = 0.3
	var right_straight: int = -1
	if not fp_gesture.is_empty():
		fp_gesture_t += delta
		if fp_gesture_t >= float(FP_GESTURE_LEN[fp_gesture]):
			fp_gesture = ""
		else:
			var pose: Dictionary = _gesture_pose(fp_gesture_t)
			var turn: Basis = Basis(Vector3.UP, gesture_yaw)
			right = turn * Vector3(pose["r"])
			left = turn * Vector3(pose["l"])
			right_palm = pose["rp"]
			left_palm = pose["lp"]
			right_curl = pose["rc"]
			left_curl = pose["lc"]
			right_straight = int(pose.get("rs", -1))
			weight = minf(1.0, delta * 18.0)
	arm_r.target = arm_r.target.lerp(right, weight)
	arm_l.target = arm_l.target.lerp(left, weight)
	arm_r.curl = lerpf(arm_r.curl, right_curl, weight)
	arm_l.curl = lerpf(arm_l.curl, left_curl, weight)
	var yaw_now: float = gesture_yaw if not fp_gesture.is_empty() else 0.0
	arm_r.yaw = yaw_now
	arm_l.yaw = yaw_now
	arm_r.palm = right_palm
	arm_r.straight = right_straight
	arm_l.palm = left_palm
	var pitch: float = ($CameraRig/Head as Node3D).rotation.x
	var show_arms: bool = not fp_gesture.is_empty() or pitch < deg_to_rad(10.0)
	for arm in [arm_r, arm_l]:
		for part in [arm.upper, arm.fore, arm.elbow, arm.cuff, arm.hand]:
			(part as Node3D).visible = show_arms
	_solve_arm(arm_r)
	_solve_arm(arm_l)
	if model_skeleton != null:
		_pose_model_arm(arm_r)
		_pose_model_arm(arm_l)

func _solve_arm(arm: FpArm) -> void:
	# Двухзвенный IK: локоть уходит вниз и наружу.
	var to_target: Vector3 = arm.target - arm.shoulder
	var dist: float = clampf(to_target.length(), 0.05, (arm.upper_len + arm.fore_len) * 0.995)
	var dir: Vector3 = to_target.normalized()
	var wrist: Vector3 = arm.shoulder + dir * dist
	var along: float = (arm.upper_len * arm.upper_len - arm.fore_len * arm.fore_len + dist * dist) / (2.0 * dist)
	var bend: float = sqrt(maxf(arm.upper_len * arm.upper_len - along * along, 0.0))
	var pole: Vector3 = Basis(Vector3.UP, arm.yaw_face) * Vector3(0.35 * arm.side, -1.0, 0.45)
	pole = (pole - dir * pole.dot(dir)).normalized()
	var elbow: Vector3 = arm.shoulder + dir * along + pole * bend
	_place_segment(arm.upper, arm.shoulder, elbow)
	_place_segment(arm.fore, elbow, wrist)
	arm.elbow.position = elbow
	var fore_dir: Vector3 = (wrist - elbow).normalized()
	_place_segment(arm.cuff, wrist - fore_dir * 0.1, wrist - fore_dir * 0.01)
	var fwd: Vector3 = fore_dir
	var up_hint: Vector3 = Vector3.UP
	match arm.palm:
		"out":
			fwd = (fore_dir + Vector3.UP * 1.5).normalized()
			up_hint = Vector3(0, 0, 1)
		"up":
			up_hint = Vector3.DOWN
		"back":
			fwd = (fore_dir + Vector3.UP * 2.5).normalized()
			up_hint = Vector3(0, 0, -1)   # тыльная сторона к остальным
	up_hint = Basis(Vector3.UP, arm.yaw) * up_hint
	if absf(fwd.dot(up_hint)) > 0.97:
		up_hint = Vector3(0, 0, 1)
	arm.hand.transform = Transform3D(Basis.looking_at(fwd, up_hint), wrist)
	arm.elbow_pos = elbow
	arm.wrist_pos = wrist
	arm.hand_fwd = fwd
	for i in range(arm.fingers.size()):
		var bend_angle: float = 0.0 if i == arm.straight else arm.curl * (1.5 if i < 4 else 0.6)
		arm.fingers[i].rotation.x = -bend_angle

func _place_segment(part: MeshInstance3D, from: Vector3, to: Vector3) -> void:
	var span: Vector3 = to - from
	var length: float = maxf(span.length(), 0.01)
	part.transform = Transform3D(Basis(Quaternion(Vector3.UP, span / length)), (from + to) / 2.0)


# ---- руки из модели персонажа: настоящие рукава и кисти KayKit, кости крутим нашим IK ----
var model_arms: Node3D
var model_skeleton: Skeleton3D
var model_key: String = ""

func _build_model_arms(scene: PackedScene, prefix: String) -> void:
	# Руки KayKit слишком толстые для вида от первого лица, поэтому сами меши не берём:
	# снимаем с текстуры модели цвета рукава, наруча и перчатки и красим ими свои тонкие руки.
	if arm_r == null or model_key == scene.resource_path:
		return
	model_key = scene.resource_path
	var body: Node3D = scene.instantiate()
	var arm_mesh: MeshInstance3D = null
	for mesh in body.find_children("*", "MeshInstance3D", true, false):
		if (mesh as Node).name == prefix + "_ArmRight":
			arm_mesh = mesh
	if arm_mesh == null or arm_mesh.mesh == null:
		body.free()
		return
	var material: Material = arm_mesh.get_active_material(0)
	if material == null:
		material = arm_mesh.mesh.surface_get_material(0)
	var texture: Texture2D = null
	if material is BaseMaterial3D:
		texture = (material as BaseMaterial3D).albedo_texture
	if texture == null:
		body.free()
		return
	var image: Image = texture.get_image()
	if image == null:
		body.free()
		return
	if image.is_compressed():
		image.decompress()
	var arrays: Array = arm_mesh.mesh.surface_get_arrays(0)
	var verts: PackedVector3Array = arrays[Mesh.ARRAY_VERTEX]
	var uvs: PackedVector2Array = arrays[Mesh.ARRAY_TEX_UV]
	body.free()
	if verts.is_empty() or uvs.size() != verts.size():
		return
	# Рука в T-позе лежит вдоль одной оси: доля пути от плеча к кисти по самой длинной оси.
	var lo: Vector3 = verts[0]
	var hi: Vector3 = verts[0]
	for v in verts:
		lo = lo.min(v)
		hi = hi.max(v)
	var size: Vector3 = hi - lo
	var axis: int = 0 if size.x >= size.y and size.x >= size.z else (1 if size.y >= size.z else 2)
	var sums: Array[Color] = [Color(0, 0, 0, 0), Color(0, 0, 0, 0), Color(0, 0, 0, 0)]
	var counts: Array[int] = [0, 0, 0]
	var w: int = image.get_width()
	var h: int = image.get_height()
	for i in range(verts.size()):
		var f: float = (verts[i][axis] - lo[axis]) / maxf(size[axis], 0.0001)
		var near_body: bool = absf(lo[axis]) < absf(hi[axis])   # плечо — ближе к центру модели
		if not near_body:
			f = 1.0 - f
		var zone: int = 0 if f < 0.5 else (1 if f < 0.75 else 2)
		var px: Color = image.get_pixel(clampi(int(uvs[i].x * w), 0, w - 1), clampi(int(uvs[i].y * h), 0, h - 1))
		sums[zone] += px
		counts[zone] += 1
	var colors: Array[Color] = []
	for zone in range(3):
		colors.append(sums[zone] / float(maxi(counts[zone], 1)) if counts[zone] > 0 else Color(0.5, 0.4, 0.3))
	sleeve_mat.albedo_color = colors[0]
	cuff_mat.albedo_color = colors[1]
	skin_mat.albedo_color = colors[2]
	var metal: float = 0.7 if prefix == "Knight" else 0.0
	sleeve_mat.metallic = metal
	cuff_mat.metallic = metal
	sleeve_mat.roughness = 0.5 if metal > 0.0 else 0.85


const PALM_ROLL: Dictionary = {"down": 0.0, "up": PI, "out": PI / 2.0, "back": -PI / 2.0}

func _pose_model_arm(arm: FpArm) -> void:
	if arm.bones.size() < 3:
		return
	var sk: Skeleton3D = model_skeleton
	var to_sk: Transform3D = sk.global_transform.affine_inverse() * $CameraRig.global_transform
	var joints: Array[Vector3] = [to_sk * arm.shoulder, to_sk * arm.elbow_pos, to_sk * arm.wrist_pos,
		to_sk * (arm.wrist_pos + arm.hand_fwd * 0.1)]
	var parent: int = sk.get_bone_parent(arm.bones[0])
	var parent_global: Transform3D = sk.get_bone_global_pose(parent) if parent >= 0 else Transform3D()
	for i in range(3):
		var bone: int = arm.bones[i]
		var rest: Transform3D = sk.get_bone_rest(bone)
		var natural: Basis = parent_global.basis * rest.basis
		var want: Vector3 = (joints[i + 1] - joints[i]).normalized()
		var have: Vector3 = natural.y.normalized()
		var global_basis: Basis = Basis(Quaternion(have, want)) * natural
		if i == 2:
			global_basis = Basis(want, float(PALM_ROLL.get(arm.palm, 0.0)) * arm.side) * global_basis
		var local_basis: Basis = (parent_global.basis.inverse() * global_basis).orthonormalized()
		sk.set_bone_pose_rotation(bone, local_basis.get_rotation_quaternion())
		parent_global = parent_global * Transform3D(local_basis, rest.origin)
	# У кистей KayKit пальцев нет — для 🖕 высовываем свой средний палец из кулака.
	arm.hand.visible = arm.straight >= 0
	if arm.straight >= 0:
		for child in arm.hand.get_children():
			(child as Node3D).visible = child == arm.fingers[arm.straight]


# ================= КУБИКИ =================
# Число всегда с сервера: кубик только «показывает» уже выпавший результат.
# Броски берём из строк 🎲 в ответе мастера (по мере открытия абзацев) и из ручных бросков игроков.

var dice_ready: bool = false
var last_roll_ms: int = -10000
var live_dice: Array[RigidBody3D] = []
const MAX_DICE_ON_TABLE := 4
var dice_answer_id: int = -999
var dice_done: int = 0
var roll_banner: Label
var roll_banner_time: float = 0.0
const D20_RE := "d20: (\\d+)(?: и (\\d+) → (\\d+))?"

func _build_dice_table() -> void:
	# Невидимая «столешница» для физики кубиков.
	var body: StaticBody3D = StaticBody3D.new()
	var shape: CollisionShape3D = CollisionShape3D.new()
	var box: BoxShape3D = BoxShape3D.new()
	box.size = Vector3(3.6, 0.1, 6.0)
	shape.shape = box
	body.position = Vector3(0, 0.99, 0)
	body.add_child(shape)
	add_child(body)
	# Бортики, чтобы кубик не улетал со стола.
	for wall in [[Vector3(0, 1.2, -3.05), Vector3(3.6, 0.4, 0.1)], [Vector3(0, 1.2, 3.05), Vector3(3.6, 0.4, 0.1)], [Vector3(-1.85, 1.2, 0), Vector3(0.1, 0.4, 6.0)], [Vector3(1.85, 1.2, 0), Vector3(0.1, 0.4, 6.0)]]:
		var rim: StaticBody3D = StaticBody3D.new()
		var rim_shape: CollisionShape3D = CollisionShape3D.new()
		var rim_box: BoxShape3D = BoxShape3D.new()
		rim_box.size = wall[1]
		rim_shape.shape = rim_box
		rim.position = wall[0]
		rim.add_child(rim_shape)
		add_child(rim)
	# Строка броска на экране, как в веб-версии.
	roll_banner = Label.new()
	roll_banner.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	roll_banner.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	roll_banner.add_theme_font_size_override("font_size", 22)
	roll_banner.add_theme_color_override("font_color", Color(1.0, 0.9, 0.6))
	roll_banner.add_theme_color_override("font_outline_color", Color(0, 0, 0))
	roll_banner.add_theme_constant_override("outline_size", 8)
	roll_banner.anchor_left = 0.15
	roll_banner.anchor_right = 0.85
	roll_banner.offset_top = 20.0
	roll_banner.offset_bottom = 120.0
	roll_banner.visible = false
	$HUD.add_child(roll_banner)

func _throw_new_dice(shown: int) -> void:
	if answer_index < 0 or answer_index != answer_history.size() - 1:
		return
	var current_id: int = int(answer_history[answer_index].get("id", -1))
	if current_id != dice_answer_id:
		dice_answer_id = current_id
		dice_done = 0 if dice_ready else shown
	if not dice_ready:
		dice_done = shown
		return
	var delay: float = 0.0
	while dice_done < shown and dice_done < answer_paragraphs.size():
		for line in answer_paragraphs[dice_done].split("\n"):
			var text: String = line.strip_edges()
			if text.begins_with("🎲"):
				_queue_roll(text, delay)
				delay += 1.3
		dice_done += 1

func _queue_roll(line: String, delay: float) -> void:
	if delay <= 0.0:
		_show_roll(line)
	else:
		get_tree().create_timer(delay).timeout.connect(func() -> void: _show_roll(line))

func _on_manual_roll(text: String) -> void:
	# Ручной бросок игрока: «Имя (Герой): d20+3 → 17 (14 +3)».
	_show_roll("🎲 " + text)

func _show_roll(line: String) -> void:
	roll_banner.text = line
	roll_banner.visible = true
	roll_banner_time = 6.0
	var value: int = _die_value(line)
	if value <= 0:
		return
	_throw_die(_thrower_position(line), value, line.contains("d20"))

func _die_value(line: String) -> int:
	# Натуральный результат d20, если он есть; иначе — первое число после «→» или «=».
	var regex: RegEx = RegEx.new()
	regex.compile(D20_RE)
	var found: RegExMatch = regex.search(line)
	if found != null:
		return int(found.get_string(3)) if found.get_string(3) != "" else int(found.get_string(1))
	var simple: RegEx = RegEx.new()
	simple.compile("→\\s*(\\d+)")
	var match_simple: RegExMatch = simple.search(line)
	if match_simple != null:
		return int(match_simple.get_string(1))
	return 0

func _thrower_position(line: String) -> Vector3:
	# Кто бросает: имя в начале строки сравниваем с героями за столом. Не нашли — бросает мастер.
	var head_text: String = line.trim_prefix("🎲").strip_edges()
	for seat in $Seats.get_children():
		for figure in seat.get_children():
			var hero_name: String = str(figure.get_meta("hero_name", ""))
			if hero_name.is_empty():
				continue
			var first_word: String = hero_name.split(" ")[0]
			if head_text.begins_with(hero_name) or head_text.contains("(" + hero_name) or (first_word.length() > 2 and head_text.begins_with(first_word)):
				var fig: Node3D = figure
				_play_throw(fig)
				if str(fig.get_meta("player_id", "")) == current_player_id and hand_r != null:
					return hand_r.global_position
				return fig.global_position + Vector3(0, 1.4, 0) + ((Vector3.ZERO - fig.global_position) * Vector3(1, 0, 1)).normalized() * 0.4
	return $Seats/MasterSeat.global_position + Vector3(0, 1.5, 0.9)

func _play_throw(figure: Node3D) -> void:
	var body: Node = figure.get_node_or_null("Body")
	if body == null:
		return
	var players: Array[Node] = body.find_children("*", "AnimationPlayer", true, false)
	if players.is_empty():
		return
	var anim: AnimationPlayer = players[0]
	if anim.has_animation("Throw"):
		anim.play("Throw")
		anim.queue("Sit_Chair_Idle")

func _throw_die(from: Vector3, value: int, is_d20: bool) -> void:
	var die: RigidBody3D = RigidBody3D.new()
	var mesh: MeshInstance3D = MeshInstance3D.new()
	var shape: CollisionShape3D = CollisionShape3D.new()
	var size: float = 0.11
	if is_d20:
		var sphere_mesh: SphereMesh = SphereMesh.new()
		sphere_mesh.radius = size * 0.6
		sphere_mesh.height = size * 1.2
		sphere_mesh.radial_segments = 6
		sphere_mesh.rings = 3
		mesh.mesh = sphere_mesh
		var sphere_shape: SphereShape3D = SphereShape3D.new()
		sphere_shape.radius = size * 0.6
		shape.shape = sphere_shape
	else:
		var cube: BoxMesh = BoxMesh.new()
		cube.size = Vector3.ONE * size
		mesh.mesh = cube
		var cube_shape: BoxShape3D = BoxShape3D.new()
		cube_shape.size = Vector3.ONE * size
		shape.shape = cube_shape
	var material: StandardMaterial3D = StandardMaterial3D.new()
	material.albedo_color = Color(0.75, 0.1, 0.12) if is_d20 else Color(0.92, 0.9, 0.85)
	material.roughness = 0.35
	mesh.material_override = material
	die.add_child(mesh)
	die.add_child(shape)
	die.mass = 0.05
	die.angular_damp = 1.5
	die.linear_damp = 0.8
	add_child(die)
	# На столе не больше 4 кубиков — самый старый исчезает.
	live_dice.append(die)
	while live_dice.size() > MAX_DICE_ON_TABLE:
		var oldest: RigidBody3D = live_dice.pop_front()
		if is_instance_valid(oldest):
			oldest.queue_free()
	if from.z < -2.55:   # мастер за ширмой: кубик вылетает из-за неё сверху
		from = Vector3(from.x * 0.5, 1.85, -2.45)
	die.global_position = from
	var target: Vector3 = Vector3(randf_range(-0.6, 0.6), 1.05, clampf(from.z * 0.3, -1.5, 1.5))
	die.linear_velocity = (target - from).normalized() * 3.2 + Vector3(0, 1.2, 0)
	die.angular_velocity = Vector3(randf_range(-20, 20), randf_range(-20, 20), randf_range(-20, 20))
	# Через секунду кубик замирает и над ним всплывает выпавшее число (с сервера).
	_sfx("dice")
	get_tree().create_timer(1.4).timeout.connect(func() -> void: _settle_die(die, value, is_d20))

func _settle_die(die: RigidBody3D, value: int, is_d20: bool = true) -> void:
	if not is_instance_valid(die):
		return
	if is_d20 and value == 20:
		_sfx("crit")
	elif is_d20 and value == 1:
		_sfx("fail")
	die.freeze = true
	if die.global_position.y < 0.95:
		die.global_position = Vector3(0, 1.1, 0)
	var number: Label3D = Label3D.new()
	number.text = str(value)
	number.font_size = 96
	number.pixel_size = 0.0025
	number.outline_size = 18
	number.billboard = BaseMaterial3D.BILLBOARD_ENABLED
	number.modulate = Color(1.0, 0.85, 0.3) if value != 20 and value != 1 else (Color(0.4, 1.0, 0.4) if value == 20 else Color(1.0, 0.3, 0.3))
	number.no_depth_test = true
	add_child(number)
	number.global_position = die.global_position + Vector3(0, 0.25, 0)
	get_tree().create_timer(6.0).timeout.connect(_cleanup_die.bind(number, die))

func _cleanup_die(number: Label3D, die: RigidBody3D) -> void:
	if is_instance_valid(number):
		number.queue_free()
	if is_instance_valid(die):
		die.queue_free()


# ================= ЛИСТ ПЕРСОНАЖА =================
# Данные — публичный party.json (то же, что видно в панели отряда веб-версии).

var party_members: Array = []
var sheet_panel: PanelContainer
var sheet_text: RichTextLabel
var sheet_hero: String = ""
var look_row: HBoxContainer

func _build_sheet() -> void:
	sheet_panel = PanelContainer.new()
	sheet_panel.anchor_left = 0.2
	sheet_panel.anchor_right = 0.8
	sheet_panel.anchor_top = 0.06
	sheet_panel.anchor_bottom = 0.94
	var style: StyleBoxFlat = StyleBoxFlat.new()
	style.bg_color = Color(0.86, 0.76, 0.56)
	style.border_color = Color(0.35, 0.22, 0.1)
	style.set_border_width_all(6)
	style.set_corner_radius_all(8)
	style.set_content_margin_all(18)
	sheet_panel.add_theme_stylebox_override("panel", style)
	var box: VBoxContainer = VBoxContainer.new()
	sheet_panel.add_child(box)
	sheet_text = RichTextLabel.new()
	sheet_text.bbcode_enabled = true
	sheet_text.size_flags_vertical = Control.SIZE_EXPAND_FILL
	sheet_text.add_theme_color_override("default_color", Color(0.15, 0.09, 0.04))
	sheet_text.add_theme_font_size_override("normal_font_size", 19)
	sheet_text.add_theme_font_size_override("bold_font_size", 19)
	box.add_child(sheet_text)
	look_row = HBoxContainer.new()
	var look_label: Label = Label.new()
	look_label.text = "Облик за столом:"
	look_label.add_theme_color_override("font_color", Color(0.15, 0.09, 0.04))
	look_row.add_child(look_label)
	var look_names: Dictionary = {"Knight": "Рыцарь", "Mage": "Маг", "Barbarian": "Варвар", "Rogue": "Разбойник", "Rogue_Hooded": "В капюшоне"}
	for model in CHARACTER_MODELS:
		var look_button: Button = Button.new()
		look_button.text = str(look_names.get(model, model))
		look_button.pressed.connect(func() -> void: _send_api("look", {"look": model}))
		look_row.add_child(look_button)
	box.add_child(look_row)
	var close_button: Button = Button.new()
	close_button.text = "Закрыть (Esc)"
	close_button.pressed.connect(_close_sheet)
	box.add_child(close_button)
	sheet_panel.visible = false
	$HUD.add_child(sheet_panel)

func _my_hero_name() -> String:
	for player_variant in connected_players:
		if player_variant is Dictionary and str(player_variant.get("id", "")) == current_player_id:
			var hero: String = str(player_variant.get("char", "")).strip_edges()
			return hero if not hero.is_empty() else str(player_variant.get("name", ""))
	return ""

func _find_member(hero_name: String) -> Dictionary:
	var wanted: String = hero_name.to_lower()
	for member_variant in party_members:
		if member_variant is Dictionary:
			var member: Dictionary = member_variant
			var name_lower: String = str(member.get("name", "")).to_lower()
			if name_lower == wanted or (not wanted.is_empty() and (name_lower.begins_with(wanted.split(" ")[0]) or wanted.begins_with(name_lower.split(" ")[0]))):
				return member
	return {}

func _open_sheet(hero_name: String, mine: bool = false) -> void:
	_sfx("paper")
	sheet_hero = hero_name
	# Выбирать облик можно только себе.
	look_row.visible = mine or hero_name == _my_hero_name()
	_render_sheet()
	sheet_panel.visible = true
	Input.mouse_mode = Input.MOUSE_MODE_VISIBLE

func _close_sheet() -> void:
	sheet_panel.visible = false

func _esc(text: Variant) -> String:
	# 104.0 → 104: JSON отдаёт числа дробными.
	if text is float and is_equal_approx(text, roundf(text)):
		return str(int(text))
	return str(text).replace("[", "[lb]")

func _render_sheet() -> void:
	var member: Dictionary = _find_member(sheet_hero)
	var out: String = "[font_size=30][b]%s[/b][/font_size]\n" % _esc(sheet_hero)
	if member.is_empty():
		sheet_text.text = out + "\n[i]Мастер ещё не завёл этого героя в панель отряда.[/i]"
		return
	var sheet: Dictionary = member.get("sheet", {}) if member.get("sheet") is Dictionary else {}
	if sheet.has("who"):
		out += "[i]%s[/i]\n" % _esc(sheet["who"])
	for bar in member.get("bars", []):
		if bar is Dictionary:
			var max_text: String = ("/" + _esc(bar.get("max"))) if bar.get("max") else ""
			out += "[b]%s[/b] %s%s    " % [_esc(bar.get("label", "")), _esc(bar.get("cur", 0)), max_text]
	out += "\n"
	if member.get("text"):
		out += "%s\n" % _esc(member["text"])
	if sheet.get("stats") is Array:
		out += "\n[b]Характеристики[/b]\n"
		for stat in sheet["stats"]:
			if stat is Array and stat.size() >= 2:
				var score: int = int(stat[1])
				var mod: int = floori((score - 10) / 2.0)
				out += "%s [b]%d[/b] (%s%d)    " % [_esc(stat[0]), score, "+" if mod >= 0 else "", mod]
		out += "\n"
	if sheet.get("kv") is Array:
		for pair in sheet["kv"]:
			if pair is Array and pair.size() >= 2:
				out += "%s [b]%s[/b]    " % [_esc(pair[0]), _esc(pair[1])]
		out += "\n"
	if sheet.get("status") is Array and not sheet["status"].is_empty():
		out += "\n[b]Состояния и метки[/b]\n"
		for status in sheet["status"]:
			out += "• %s\n" % _esc(status)
	if sheet.get("abil") is Array and not sheet["abil"].is_empty():
		out += "\n[b]Способности · цена в мане[/b]\n"
		for row in sheet["abil"]:
			if row is Array and row.size() >= 2:
				out += "[b]%s:[/b] %s\n" % [_esc(row[0]), _esc(", ".join(PackedStringArray(row[1]))) if row[1] is Array else _esc(row[1])]
	if sheet.has("gear"):
		out += "\n[b]Снаряжение[/b]\n%s\n" % _esc(sheet["gear"])
	if sheet.has("money"):
		out += "\n💰 %s\n" % _esc(sheet["money"])
	var items: Array = member.get("items", []) if member.get("items") is Array else []
	if not items.is_empty():
		out += "\n[b]Инвентарь (%d)[/b]\n" % items.size()
		for item in items:
			if item is Dictionary:
				var qty: String = (" ×" + str(item.get("qty"))) if item.get("qty") != null and int(item.get("qty")) != 1 else ""
				var note: String = (" — [i]" + _esc(item.get("note")) + "[/i]") if item.get("note") else ""
				out += "• %s%s%s\n" % [_esc(item.get("name", "")), qty, note]
			else:
				out += "• %s\n" % _esc(item)
	sheet_text.text = out

func _clicked_figure(screen_position: Vector2) -> String:
	# Клик по чужому герою за столом → его имя (луч из камеры рядом с «грудью» фигуры).
	var camera: Camera3D = $CameraRig/Head/Camera3D
	var point: Vector2 = screen_position
	if Input.mouse_mode == Input.MOUSE_MODE_CAPTURED:
		point = get_viewport().get_visible_rect().size / 2.0
	var origin: Vector3 = camera.project_ray_origin(point)
	var direction: Vector3 = camera.project_ray_normal(point)
	var best: String = ""
	var best_distance: float = 0.5
	for seat in $Seats.get_children():
		for figure in seat.get_children():
			if not figure is Node3D or str(figure.get_meta("player_id", "")) == current_player_id:
				continue
			var fig: Node3D = figure
			var chest: Vector3 = fig.global_position + Vector3(0, 1.3, 0)
			var along: float = (chest - origin).dot(direction)
			if along <= 0.0:
				continue
			var miss: float = (origin + direction * along).distance_to(chest)
			if miss < best_distance:
				best_distance = miss
				best = str(fig.get_meta("hero_name", ""))
	return best


# Второй лист на столе — «лист персонажа»: рядом с листом ответа, повёрнут под углом.
# Для своего места клик открывает свой лист (C — то же самое).
var char_sheet_spots: Dictionary = {}
var dossiers: Dictionary = {}
# Наклон досье к игроку (градусы). Если криво — менять тут.
const DOSSIER_TILT := 15.0

func _build_char_sheets() -> void:
	# «Досье» героя на столе: имя + пустой значок аватарки (как в мессенджерах без фото).
	var paper: StandardMaterial3D = StandardMaterial3D.new()
	paper.albedo_color = Color(0.82, 0.88, 0.95)
	paper.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	var grey_light: StandardMaterial3D = StandardMaterial3D.new()
	grey_light.albedo_color = Color(0.78, 0.8, 0.84)
	grey_light.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	var grey_dark: StandardMaterial3D = StandardMaterial3D.new()
	grey_dark.albedo_color = Color(0.55, 0.58, 0.64)
	grey_dark.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	for seat in $Seats.get_children():
		var s: Node3D = seat
		if s.name == "MasterSeat":
			continue
		var side: float = -1.0 if s.position.x < 0.0 else 1.0
		var spot: Vector3 = Vector3(s.position.x + (0.5 if side < 0.0 else -0.5), 1.046, s.position.z + 0.48 * side)
		var dossier: MeshInstance3D = MeshInstance3D.new()
		var box: BoxMesh = BoxMesh.new()
		box.size = Vector3(0.3, 0.01, 0.4)
		dossier.mesh = box
		dossier.material_override = paper
		dossier.position = spot
		# Текст читается так же, как лист ответа (+180° к месту), и чуть развёрнут к игроку.
		dossier.rotation_degrees.y = s.rotation_degrees.y - DOSSIER_TILT * side
		dossier.visible = false
		add_child(dossier)
		var title: Label3D = Label3D.new()
		title.text = "ДОСЬЕ"
		title.font_size = 36
		title.pixel_size = 0.0011
		title.modulate = Color(0.1, 0.12, 0.25)
		title.outline_size = 0
		title.rotation_degrees.x = -90.0
		title.position = Vector3(0, 0.006, -0.16)
		dossier.add_child(title)
		# Пустая аватарка: серый круг, на нём «голова» и «плечи».
		var circle: MeshInstance3D = MeshInstance3D.new()
		var disc: CylinderMesh = CylinderMesh.new()
		disc.top_radius = 0.075
		disc.bottom_radius = 0.075
		disc.height = 0.002
		circle.mesh = disc
		circle.material_override = grey_light
		circle.position = Vector3(0, 0.006, -0.04)
		dossier.add_child(circle)
		var head_dot: MeshInstance3D = MeshInstance3D.new()
		var head_disc: CylinderMesh = CylinderMesh.new()
		head_disc.top_radius = 0.025
		head_disc.bottom_radius = 0.025
		head_disc.height = 0.002
		head_dot.mesh = head_disc
		head_dot.material_override = grey_dark
		head_dot.position = Vector3(0, 0.008, -0.06)
		dossier.add_child(head_dot)
		var shoulders: MeshInstance3D = MeshInstance3D.new()
		var shoulder_disc: CylinderMesh = CylinderMesh.new()
		shoulder_disc.top_radius = 0.045
		shoulder_disc.bottom_radius = 0.045
		shoulder_disc.height = 0.002
		shoulders.mesh = shoulder_disc
		shoulders.material_override = grey_dark
		shoulders.position = Vector3(0, 0.008, -0.0)
		shoulders.scale = Vector3(1.0, 1.0, 0.55)
		dossier.add_child(shoulders)
		var hero_label: Label3D = Label3D.new()
		hero_label.name = "HeroName"
		hero_label.text = ""
		hero_label.font_size = 30
		hero_label.pixel_size = 0.0011
		hero_label.modulate = Color(0.1, 0.12, 0.25)
		hero_label.outline_size = 0
		hero_label.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
		hero_label.width = 240.0
		hero_label.rotation_degrees.x = -90.0
		hero_label.position = Vector3(0, 0.006, 0.09)
		dossier.add_child(hero_label)
		char_sheet_spots[s.name] = spot
		dossiers[s.name] = dossier

func _update_dossiers() -> void:
	# Досье лежит только там, где сидит игрок, и подписано именем его героя.
	for seat_name in dossiers.keys():
		var dossier: MeshInstance3D = dossiers[seat_name]
		var seat: Node3D = $Seats.get_node(str(seat_name))
		var figure: Node = seat.get_node_or_null("Hero")
		dossier.visible = figure != null and not figure.is_queued_for_deletion()
		if dossier.visible:
			var label: Label3D = dossier.get_node("HeroName")
			label.text = str(figure.get_meta("hero_name", ""))

func _clicked_char_sheet(screen_position: Vector2) -> bool:
	var camera: Camera3D = $CameraRig/Head/Camera3D
	var point: Vector2 = screen_position
	if Input.mouse_mode == Input.MOUSE_MODE_CAPTURED:
		point = get_viewport().get_visible_rect().size / 2.0
	var origin: Vector3 = camera.project_ray_origin(point)
	var direction: Vector3 = camera.project_ray_normal(point)
	if direction.y > -0.01:
		return false
	var hit: Vector3 = origin + direction * ((1.05 - origin.y) / direction.y)
	var mine: Vector3 = $CameraRig.global_position
	for key in char_sheet_spots.keys():
		var spot: Vector3 = char_sheet_spots[key]
		# Только свой лист: тот, что ближе всего к моему месту.
		if Vector2(spot.x - mine.x, spot.z - mine.z).length() > 0.9:
			continue
		if Vector2(hit.x - spot.x, hit.z - spot.z).length() < 0.24:
			return true
	return false


func _refresh_local_players() -> void:
	local_list.clear()
	var file: FileAccess = FileAccess.open(_project_root().path_join("data/players.json"), FileAccess.READ)
	if file == null:
		local_label.visible = false
		local_list.visible = false
		return
	var data: Variant = JSON.parse_string(file.get_as_text())
	if not data is Dictionary:
		return
	for token_key in data.keys():
		var player: Variant = data[token_key]
		if player is Dictionary:
			var hero: String = str(player.get("char", ""))
			var line: String = str(player.get("name", "?")) + ("  (" + hero + ")" if not hero.is_empty() else "") + ("  ★ хост" if bool(player.get("host", false)) else "")
			var index: int = local_list.add_item(line)
			local_list.set_item_metadata(index, str(token_key))

func _on_local_player_selected(index: int) -> void:
	_start_game("127.0.0.1:8765", str(local_list.get_item_metadata(index)))


# ================= КУДА СМОТРЯТ ДРУГИЕ =================
# Свой поворот головы шлём серверу ~4 раза в секунду (только если изменился),
# чужие — поворачивают фигуру соседа за столом.

var pose_request: HTTPRequest
var pose_timer: float = 0.0
var last_sent_yaw: float = 999.0
var pose_targets: Dictionary = {}
const BODY_TURN := 0.8

func _update_poses(delta: float) -> void:
	if pose_request == null:
		pose_request = HTTPRequest.new()
		pose_request.timeout = 2.0
		add_child(pose_request)
	pose_timer -= delta
	var my_yaw: float = rad_to_deg(camera_yaw)
	if pose_timer <= 0.0 and absf(my_yaw - last_sent_yaw) > 3.0 and not connect_panel.visible \
			and pose_request.get_http_client_status() == HTTPClient.STATUS_DISCONNECTED:
		pose_timer = 0.25
		last_sent_yaw = my_yaw
		var token: String = active_token
		if not token.is_empty():
			var body: String = JSON.stringify({"token": token, "yaw": my_yaw, "pitch": rad_to_deg(camera_pitch)})
			pose_request.request("http://%s/api/pose" % _host_address(), ["Content-Type: application/json"], HTTPClient.METHOD_POST, body)
	# Плавно доворачиваем соседей.
	for seat in $Seats.get_children():
		for figure in seat.get_children():
			var player_id: String = str(figure.get_meta("player_id", ""))
			if player_id.is_empty() or not pose_targets.has(player_id):
				continue
			var body_node: Node3D = figure.get_node_or_null("Body")
			if body_node == null:
				continue
			var target: float = 180.0 + float(pose_targets[player_id]) * BODY_TURN
			body_node.rotation_degrees.y = lerpf(body_node.rotation_degrees.y, target, minf(1.0, delta * 6.0))
			# Кивок: наклон корпуса вперёд/назад по взгляду.
			var nod: float = float(pose_pitch.get(player_id, 0.0)) * 0.15
			body_node.rotation_degrees.x = lerpf(body_node.rotation_degrees.x, nod, minf(1.0, delta * 6.0))


# ================= ПАКЕТ А: ЗВУКИ, ПИНГ, ЖЕСТЫ, ИНДИКАТОРЫ =================

var pose_pitch: Dictionary = {}
var typing_until: Dictionary = {}
var last_typing_ms: int = -10000
var indicator_timer: float = 0.0
const SFX := "res://assets/sfx/"
const GESTURES: Dictionary = {
	"wave": {"anim": "Interact", "icon": "👋"},
	"cheer": {"anim": "Cheer", "icon": "🎉"},
	"shrug": {"anim": "Hit_B", "icon": "🤷"},
	"knock": {"anim": "Unarmed_Melee_Attack_Punch_A", "icon": "✊"},
	"finger": {"anim": "Interact", "icon": "🖕"},
}

func _sfx(sound: String, volume_db: float = -6.0) -> void:
	var path: String = SFX + sound + ".wav"
	if not ResourceLoader.exists(path):
		return
	var player: AudioStreamPlayer = AudioStreamPlayer.new()
	player.stream = load(path)
	player.volume_db = volume_db
	add_child(player)
	player.play()
	player.finished.connect(player.queue_free)

var ambience_player: AudioStreamPlayer

func _build_ambience() -> void:
	# Фон таверны: гул и треск огня по кругу, тихо.
	var path: String = SFX + "tavern.wav"
	if not ResourceLoader.exists(path):
		return
	var stream: AudioStreamWAV = load(path)
	stream.loop_mode = AudioStreamWAV.LOOP_FORWARD
	stream.loop_begin = 0
	stream.loop_end = int(stream.get_length() * stream.mix_rate)
	var player: AudioStreamPlayer = AudioStreamPlayer.new()
	player.stream = stream
	player.volume_db = -20.0
	add_child(player)
	player.play()
	ambience_player = player

func _on_action_typing() -> void:
	# «✍ пишет…» над головой — не чаще раза в 2.5 с.
	var now_ms: int = Time.get_ticks_msec()
	if now_ms - last_typing_ms > 2500:
		last_typing_ms = now_ms
		_send_api("typing", {})

func _table_point_under_aim() -> Vector3:
	var camera: Camera3D = $CameraRig/Head/Camera3D
	var point: Vector2 = get_viewport().get_mouse_position()
	if Input.mouse_mode == Input.MOUSE_MODE_CAPTURED:
		point = get_viewport().get_visible_rect().size / 2.0
	var origin: Vector3 = camera.project_ray_origin(point)
	var direction: Vector3 = camera.project_ray_normal(point)
	if direction.y > -0.01:
		return Vector3(0, -1, 0)
	var hit: Vector3 = origin + direction * ((1.05 - origin.y) / direction.y)
	if absf(hit.x) > 1.8 or absf(hit.z) > 3.0:
		return Vector3(0, -1, 0)
	return hit

func _figure_by_id(player_id: String) -> Node3D:
	for seat in $Seats.get_children():
		for figure in seat.get_children():
			if str(figure.get_meta("player_id", "")) == player_id:
				return figure
	return null

func _on_fx(payload: Dictionary) -> void:
	var kind: String = str(payload.get("kind", ""))
	var who: String = str(payload.get("id", ""))
	if kind == "ping":
		_show_ping(Vector3(float(payload.get("x", 0.0)), 1.06, float(payload.get("z", 0.0))))
		return
	if not GESTURES.has(kind):
		return
	var gesture: Dictionary = GESTURES[kind]
	if kind == "knock":
		for i in range(3):
			get_tree().create_timer(0.33 * (i + 1) - 0.02).timeout.connect(_sfx.bind("knock", -4.0))
	if who == current_player_id:
		play_fp_gesture(kind)   # своя фигура скрыта — жест показываем своими руками
	var figure: Node3D = _figure_by_id(who)
	if figure == null:
		return
	var body: Node = figure.get_node_or_null("Body")
	if body != null:
		var anim_players: Array[Node] = body.find_children("*", "AnimationPlayer", true, false)
		if not anim_players.is_empty():
			var anim: AnimationPlayer = anim_players[0]
			if anim.has_animation(str(gesture["anim"])):
				anim.play(str(gesture["anim"]))
				anim.queue("Sit_Chair_Idle")
	var icon: Label3D = Label3D.new()
	icon.text = str(gesture["icon"])
	icon.font_size = 96
	icon.pixel_size = 0.004
	icon.billboard = BaseMaterial3D.BILLBOARD_ENABLED
	icon.no_depth_test = true
	figure.add_child(icon)
	icon.position = Vector3(0, 2.6, 0)
	var tween: Tween = create_tween()
	tween.tween_property(icon, "position:y", 3.0, 2.0)
	tween.tween_callback(icon.queue_free)

func _show_ping(spot: Vector3) -> void:
	_sfx("ping")
	var ring: MeshInstance3D = MeshInstance3D.new()
	var torus: TorusMesh = TorusMesh.new()
	torus.inner_radius = 0.1
	torus.outer_radius = 0.14
	ring.mesh = torus
	var glow: StandardMaterial3D = StandardMaterial3D.new()
	glow.albedo_color = Color(1.0, 0.85, 0.2)
	glow.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	glow.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	ring.material_override = glow
	add_child(ring)
	ring.global_position = spot
	var light: OmniLight3D = OmniLight3D.new()
	light.light_color = Color(1.0, 0.85, 0.3)
	light.light_energy = 2.0
	light.omni_range = 1.2
	ring.add_child(light)
	light.position = Vector3(0, 0.2, 0)
	var tween: Tween = create_tween()
	tween.set_parallel(true)
	tween.tween_property(ring, "scale", Vector3(3, 1, 3), 1.5)
	tween.tween_property(glow, "albedo_color:a", 0.0, 1.5)
	tween.tween_property(light, "light_energy", 0.0, 1.5)
	tween.chain().tween_callback(ring.queue_free)

func _update_indicators(delta: float) -> void:
	# Над головами: «✓ готов» и «✍ пишет…».
	indicator_timer -= delta
	if indicator_timer > 0.0:
		return
	indicator_timer = 0.3
	var now_ms: int = Time.get_ticks_msec()
	var ready_ids: Dictionary = {}
	for player_variant in connected_players:
		if player_variant is Dictionary and bool(player_variant.get("ready", false)):
			ready_ids[str(player_variant.get("id", ""))] = true
	for seat in $Seats.get_children():
		for figure in seat.get_children():
			if not figure is Node3D:
				continue
			var player_id: String = str(figure.get_meta("player_id", ""))
			var status: Label3D = figure.get_node_or_null("Status")
			if status == null:
				status = Label3D.new()
				status.name = "Status"
				status.font_size = 40
				status.pixel_size = 0.004
				status.outline_size = 10
				status.billboard = BaseMaterial3D.BILLBOARD_ENABLED
				status.position = Vector3(0, 1.9, 0)
				figure.add_child(status)
			var text: String = ""
			if int(typing_until.get(player_id, 0)) > now_ms:
				text = "✍ пишет…"
				status.modulate = Color(0.8, 0.9, 1.0)
			elif ready_ids.has(player_id):
				text = "✓ готов"
				status.modulate = Color(0.5, 1.0, 0.5)
			status.text = text
