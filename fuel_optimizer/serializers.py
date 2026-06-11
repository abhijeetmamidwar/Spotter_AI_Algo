from rest_framework import serializers


class RouteRequestSerializer(serializers.Serializer):
    """Validates the start/finish inputs for the optimizer endpoint."""
    start_location = serializers.CharField(max_length=255, trim_whitespace=True)
    finish_location = serializers.CharField(max_length=255, trim_whitespace=True)

    def to_internal_value(self, data):
        # Accept "end_location" as an alias for "finish_location".
        if 'finish_location' not in data and 'end_location' in data:
            data = {**data, 'finish_location': data['end_location']}
        return super().to_internal_value(data)
