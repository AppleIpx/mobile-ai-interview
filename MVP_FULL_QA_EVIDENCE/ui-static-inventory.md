# Статический реестр UI-элементов и обработчиков

Источник: AST фактических исходников; строки отражают объявления, а не факт исполнения. Безымянные компоненты и динамические действия требуют ручной сверки.

## ../mobile/aiinterview/app.py

| Строка | Элемент | key | Обработчики |
|---:|---|---|---|
| 302 | `ft.IconButton` | `'result_next_top'` | `on_click=lambda _e: self.page.run_task(self.next_after_result)` |
| 312 | `ft.IconButton` | `'summary_history_top'` | `on_click=lambda _e: self.replace_route('history')` |
| 318 | `ft.IconButton` | `'summary_statistics_top'` | `on_click=lambda _e: self.switch_tab('statistics')` |
| 328 | `ft.IconButton` | `f'{name}_send_top'` | `on_click=lambda _e: self.page.run_task(self.submit_from_draft, name)` |
| 336 | `ft.IconButton` | `'question_finish'` | `on_click=lambda _e: self.confirm_finish()` |
| 346 | `ft.IconButton` | `'profile_logout_top'` | `on_click=lambda _e: self.confirm_logout()` |
| 362 | `ui.app_bar` | `—` | `on_back=lambda _e: self.back()` |
| 395 | `ui.error_banner` | `'app_error'` | `on_retry=(lambda _e: self.page.run_task(self._invoke, self.retry_action)) if self.retry_action is not None and time.monotonic() >= self._retry_not_before else None` |
| 454 | `ui.loading_view` | `'startup_loading'` | `—` |
| 465 | `ui.primary_button` | `'startup_retry'` | `—` |
| 471 | `ui.error_banner` | `'startup_error_banner'` | `on_retry=None` |
| 473 | `ui.secondary_button` | `'startup_to_login'` | `—` |
| 2238 | `ui.text_button` | `'confirm_cancel'` | `—` |
| 2239 | `ft.TextButton` | `'confirm_ok'` | `on_click=_run` |

## ../mobile/aiinterview/ui/components.py

| Строка | Элемент | key | Обработчики |
|---:|---|---|---|
| 51 | `ft.Container` | `key` | `on_click=on_click` |
| 63 | `ft.Text` | `key` | `—` |
| 72 | `ft.Text` | `key` | `—` |
| 81 | `ft.Text` | `key` | `—` |
| 93 | `ft.FilledButton` | `key` | `on_click=on_click` |
| 116 | `ft.OutlinedButton` | `key` | `on_click=on_click` |
| 139 | `ft.TextButton` | `key` | `on_click=on_click` |
| 159 | `ft.FilledButton` | `key` | `on_click=on_click` |
| 182 | `ft.Container` | `key` | `—` |
| 244 | `ft.TextField` | `key` | `on_change=on_change, on_submit=on_submit` |
| 315 | `ft.TextButton` | `—` | `on_click=on_retry` |
| 322 | `ft.Container` | `key` | `—` |
| 332 | `ft.Container` | `'offline_banner'` | `—` |
| 343 | `ft.TextButton` | `'offline_retry'` | `on_click=on_refresh` |
| 377 | `ft.Container` | `key` | `—` |
| 386 | `ft.Container` | `key` | `—` |
| 410 | `ft.Container` | `key` | `—` |
| 447 | `chip` | `'question_mode'` | `—` |
| 646 | `score_badge` | `'summary_score'` | `—` |
| 654 | `muted` | `'summary_counts'` | `—` |
| 693 | `ft.NavigationBar` | `—` | `on_change=on_change` |
| 711 | `ft.IconButton` | `'appbar_back'` | `on_click=on_back` |

## ../mobile/aiinterview/ui/screens/auth.py

| Строка | Элемент | key | Обработчики |
|---:|---|---|---|
| 36 | `ui.form_field` | `'login_email'` | `on_change=lambda e: setattr(app, 'auth_email', e.control.value)` |
| 45 | `ui.form_field` | `'login_password'` | `on_change=lambda e: setattr(app, 'auth_password', e.control.value), on_submit=lambda e: app.page.run_task(_submit_login, app)` |
| 85 | `ui.section_title` | `'login_title'` | `—` |
| 89 | `ui.primary_button` | `'login_submit'` | `—` |
| 100 | `ui.text_button` | `'login_register_link'` | `—` |
| 122 | `ui.form_field` | `'register_name'` | `on_change=lambda e: setattr(app, 'auth_name', e.control.value)` |
| 129 | `ui.form_field` | `'register_email'` | `on_change=lambda e: setattr(app, 'auth_email', e.control.value)` |
| 136 | `ui.form_field` | `'register_password'` | `on_change=lambda e: setattr(app, 'auth_password', e.control.value), on_submit=lambda e: app.page.run_task(_submit_register, app)` |
| 181 | `ui.section_title` | `'register_title'` | `—` |
| 186 | `ui.primary_button` | `'register_submit'` | `—` |
| 197 | `ui.text_button` | `'register_login_link'` | `—` |

## ../mobile/aiinterview/ui/screens/clarification.py

| Строка | Элемент | key | Обработчики |
|---:|---|---|---|
| 18 | `ft.SegmentedButton` | `'clarification_input_mode'` | `on_change=_changed` |
| 38 | `ui.form_field` | `'clarification_text'` | `on_change=lambda e: app.save_text_draft(item.id, 'clarification', e.control.value)` |
| 62 | `ui.primary_button` | `'clarification_submit'` | `—` |
| 90 | `ui.primary_button` | `'clarification_home'` | `—` |
| 130 | `ui.card` | `'clarification_card'` | `—` |
| 144 | `ft.Text` | `'clarification_question'` | `—` |
| 170 | `ui.text_button` | `'clarification_skip'` | `—` |

## ../mobile/aiinterview/ui/screens/consent.py

| Строка | Элемент | key | Обработчики |
|---:|---|---|---|
| 82 | `ui.primary_button` | `'consent_accept'` | `—` |
| 89 | `ui.text_button` | `'consent_decline'` | `—` |

## ../mobile/aiinterview/ui/screens/history.py

| Строка | Элемент | key | Обработчики |
|---:|---|---|---|
| 65 | `ui.primary_button` | `f'history_continue_{interview.id}'` | `—` |
| 74 | `ui.text_button` | `f'history_open_{interview.id}'` | `—` |
| 82 | `ui.card` | `f'history_item_{interview.id}'` | `—` |
| 94 | `ft.IconButton` | `'history_refresh'` | `on_click=lambda _e: app.page.run_task(app.load_history, True)` |
| 102 | `ft.Dropdown` | `'history_filter'` | `on_select=lambda e: app.set_history_filter(e.control.value or 'all')` |
| 106 | `ft.DropdownOption` | `key` | `—` |
| 115 | `ui.loading_view` | `'history_loading'` | `—` |
| 119 | `ui.error_banner` | `'history_error'` | `on_retry=lambda _e: app.page.run_task(app.load_history, True)` |
| 128 | `ui.empty_state` | `'history_empty'` | `—` |
| 132 | `ui.primary_button` | `'history_home'` | `—` |
| 144 | `ui.secondary_button` | `'history_load_more'` | `—` |
| 152 | `ui.loading_view` | `'history_loading_more'` | `—` |

## ../mobile/aiinterview/ui/screens/home.py

| Строка | Элемент | key | Обработчики |
|---:|---|---|---|
| 12 | `ft.Container` | `key` | `on_click=on_click` |
| 79 | `ui.primary_button` | `'home_consent'` | `—` |
| 94 | `ui.card` | `'home_active_card'` | `—` |
| 114 | `ui.primary_button` | `'home_continue'` | `—` |
| 128 | `ui.card` | `'home_start_card'` | `—` |
| 143 | `ui.primary_button` | `'home_start_training'` | `—` |
| 149 | `ui.secondary_button` | `'home_start_interview'` | `—` |
| 168 | `_quick_link` | `'home_link_history'` | `—` |
| 175 | `_quick_link` | `'home_link_statistics'` | `—` |
| 182 | `_quick_link` | `'home_link_profile'` | `—` |

## ../mobile/aiinterview/ui/screens/processing.py

| Строка | Элемент | key | Обработчики |
|---:|---|---|---|
| 14 | `ui.loading_view` | `'processing_loading'` | `—` |
| 16 | `ui.card` | `'processing_card'` | `—` |
| 20 | `ft.Text` | `'processing_state'` | `—` |
| 27 | `ui.muted` | `'processing_hint'` | `—` |
| 68 | `ft.Text` | `'processing_error'` | `—` |
| 78 | `ui.primary_button` | `'processing_retry'` | `—` |
| 84 | `ui.secondary_button` | `'processing_finish'` | `—` |
| 99 | `ui.text_button` | `'processing_home'` | `—` |

## ../mobile/aiinterview/ui/screens/profile.py

| Строка | Элемент | key | Обработчики |
|---:|---|---|---|
| 17 | `ft.SegmentedButton` | `'profile_theme'` | `on_change=_changed` |
| 32 | `ft.Text` | `'profile_connection_message'` | `—` |
| 45 | `ui.form_field` | `'profile_backend_url'` | `on_change=_edited` |
| 54 | `ui.secondary_button` | `'profile_check_backend'` | `—` |
| 57 | `ui.primary_button` | `'profile_save_backend'` | `—` |
| 106 | `ui.form_field` | `'profile_name'` | `—` |
| 119 | `ui.primary_button` | `'profile_save_name'` | `—` |
| 151 | `ui.text_button` | `'profile_consent'` | `—` |
| 161 | `ui.secondary_button` | `'profile_delete_audio'` | `—` |
| 172 | `ui.danger_button` | `'profile_delete_account'` | `—` |
| 178 | `ui.text_button` | `'profile_logout'` | `—` |

## ../mobile/aiinterview/ui/screens/question.py

| Строка | Элемент | key | Обработчики |
|---:|---|---|---|
| 19 | `ft.SegmentedButton` | `'question_input_mode'` | `on_change=_changed` |
| 39 | `ui.form_field` | `'question_text'` | `on_change=lambda e: app.save_text_draft(item.id, 'main', e.control.value)` |
| 70 | `ui.primary_button` | `'question_send'` | `—` |
| 104 | `ui.primary_button` | `'question_home'` | `—` |
| 112 | `ui.card` | `'question_card'` | `—` |
| 124 | `ft.Text` | `'question_text_body'` | `—` |
| 153 | `ui.text_button` | `'question_skip'` | `—` |

## ../mobile/aiinterview/ui/screens/result.py

| Строка | Элемент | key | Обработчики |
|---:|---|---|---|
| 19 | `ui.primary_button` | `'result_home'` | `—` |
| 32 | `ui.primary_button` | `'result_back_question'` | `—` |
| 46 | `ui.primary_button` | `'result_retry_wait'` | `—` |
| 62 | `ui.primary_button` | `'result_summary'` | `—` |
| 72 | `ui.primary_button` | `'result_next'` | `—` |
| 78 | `ui.text_button` | `'result_finish'` | `—` |

## ../mobile/aiinterview/ui/screens/setup.py

| Строка | Элемент | key | Обработчики |
|---:|---|---|---|
| 19 | `ft.SegmentedButton` | `'setup_mode'` | `on_change=_changed` |
| 36 | `ft.SegmentedButton` | `'setup_level'` | `on_change=_changed` |
| 52 | `ft.DropdownOption` | `item.id` | `—` |
| 64 | `ft.Dropdown` | `'setup_specialization'` | `on_select=_selected` |
| 85 | `ft.Radio` | `f'setup_topic_option_{index + 1}'` | `—` |
| 93 | `ft.RadioGroup` | `'setup_topic_radio'` | `on_change=lambda e: app.toggle_setup_topic(e.control.value) if e.control.value else None` |
| 108 | `ft.Checkbox` | `f'setup_topic_option_{index + 1}'` | `on_change=lambda e, topic_id=topic.id: app.toggle_setup_topic(topic_id)` |
| 127 | `ft.IconButton` | `'setup_count_minus'` | `on_click=_minus` |
| 146 | `ft.IconButton` | `'setup_count_plus'` | `on_click=_plus` |
| 169 | `ui.error_banner` | `'setup_no_questions'` | `—` |
| 176 | `ft.Container` | `'setup_shortage'` | `—` |
| 195 | `ui.section_title` | `'setup_mode_title'` | `—` |
| 206 | `ui.loading_view` | `'setup_loading'` | `—` |
| 214 | `ui.primary_button` | `'setup_retry'` | `—` |
| 243 | `ft.Container` | `'setup_error'` | `—` |
| 252 | `ui.card` | `'setup_conflict'` | `—` |
| 267 | `ui.primary_button` | `'setup_continue_active'` | `—` |
| 272 | `ui.text_button` | `'setup_conflict_close'` | `—` |
| 295 | `ui.muted` | `'setup_validation'` | `—` |
| 297 | `ui.primary_button` | `'setup_submit'` | `—` |

## ../mobile/aiinterview/ui/screens/statistics.py

| Строка | Элемент | key | Обработчики |
|---:|---|---|---|
| 19 | `ui.loading_view` | `'statistics_loading'` | `—` |
| 27 | `ft.IconButton` | `'statistics_refresh'` | `on_click=lambda _e: app.page.run_task(app.load_statistics)` |
| 38 | `ui.error_banner` | `'statistics_error'` | `on_retry=lambda _e: app.page.run_task(app.load_statistics)` |
| 50 | `ui.empty_state` | `'statistics_empty'` | `—` |
| 54 | `ui.primary_button` | `'statistics_home'` | `—` |
| 70 | `ui.card` | `'statistics_summary'` | `—` |

## ../mobile/aiinterview/ui/screens/summary.py

| Строка | Элемент | key | Обработчики |
|---:|---|---|---|
| 53 | `ui.loading_view` | `'summary_loading'` | `—` |
| 59 | `ui.primary_button` | `'summary_home'` | `—` |
| 71 | `ui.primary_button` | `'summary_continue'` | `—` |
| 107 | `ui.primary_button` | `'summary_to_history'` | `—` |
| 113 | `ui.secondary_button` | `'summary_to_statistics'` | `—` |
| 119 | `ui.text_button` | `'summary_home_button'` | `—` |

## ../mobile/aiinterview/ui/screens/transcript.py

| Строка | Элемент | key | Обработчики |
|---:|---|---|---|
| 21 | `ui.primary_button` | `'transcript_home'` | `—` |
| 40 | `ui.form_field` | `'transcript_text'` | `on_change=lambda e: app.save_text_draft(item.id, kind, e.control.value)` |
| 102 | `ui.primary_button` | `'transcript_submit'` | `—` |
| 109 | `ui.text_button` | `'transcript_back'` | `—` |

## ../mobile/aiinterview/ui/screens/voice.py

| Строка | Элемент | key | Обработчики |
|---:|---|---|---|
| 26 | `ft.Text` | `f'{prefix}_timer'` | `—` |
| 44 | `ui.danger_button` | `f'{prefix}_stop_record'` | `—` |
| 51 | `ui.text_button` | `f'{prefix}_cancel_record'` | `—` |
| 66 | `ui.card` | `f'{prefix}_audio_ready'` | `—` |
| 87 | `ui.secondary_button` | `f'{prefix}_play'` | `—` |
| 96 | `ui.text_button` | `f'{prefix}_delete_audio'` | `—` |
| 115 | `ui.secondary_button` | `f'{prefix}_rerecord'` | `—` |
| 123 | `ui.primary_button` | `f'{prefix}_upload'` | `—` |
| 143 | `ui.card` | `f'{prefix}_permission_error'` | `—` |
| 160 | `ui.secondary_button` | `f'{prefix}_permission_retry'` | `—` |
| 165 | `ui.text_button` | `f'{prefix}_text_fallback'` | `—` |
| 195 | `ui.primary_button` | `f'{prefix}_record'` | `—` |

