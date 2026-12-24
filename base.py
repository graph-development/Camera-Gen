"""What every button needs: the active camera."""


def active_camera(context):
    cam = context.scene.camera
    return cam if cam is not None and cam.type == 'CAMERA' else None


class _NeedsCamera:
    @classmethod
    def poll(cls, context):
        return active_camera(context) is not None
