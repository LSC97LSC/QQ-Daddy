"""Select the requested ONNX Runtime device and report the active execution provider."""
def device_label(provider):
    return 'CPU' if provider == 'CPUExecutionProvider' else 'GPU · ' + provider.replace('ExecutionProvider', '')


def ort_session(path, options, device='auto'):
    import onnxruntime as ort
    if device not in ('auto', 'cpu', 'gpu'):
        raise ValueError('设备选项无效 / Use auto, cpu or gpu')
    installed = set(ort.get_available_providers())
    accelerators = [ep for ep in ('DmlExecutionProvider', 'CUDAExecutionProvider', 'CoreMLExecutionProvider')
                    if ep in installed]
    if device == 'gpu' and not accelerators:
        raise RuntimeError('没有可用的 GPU 执行器，请选择 CPU / No compatible GPU. Select CPU.')
    errors = []
    choices = [] if device == 'cpu' else accelerators
    if device != 'gpu':
        choices = [*choices, 'CPUExecutionProvider']
    for provider in choices:
        try:
            entry = (provider, {'performance_preference': 'high_performance'}) if provider == 'DmlExecutionProvider' else provider
            session = ort.InferenceSession(str(path), options, providers=[entry])
            session.disable_fallback()
            if session.get_providers()[0] != provider:
                raise RuntimeError('Requested execution provider did not initialize')
            return session
        except Exception as exc:
            errors.append(f'{provider}: {exc}')
    message = ('GPU 初始化失败，可选择 CPU / GPU initialization failed. Select CPU.'
               if device == 'gpu' else '模型初始化失败 / Model initialization failed')
    raise RuntimeError(message + '\n' + '\n'.join(errors))
