from rest_framework import serializers
from django.contrib.auth import authenticate
from core.models import  User, TutorProfile, StudentProfile,Category

class StudentRegistrationSerializer(serializers.ModelSerializer):
    full_name = serializers.CharField(write_only=True)
    state = serializers.CharField(write_only=True)    # new
    city = serializers.CharField(write_only=True)     # new
    pincode = serializers.CharField(write_only=True)  # new
    profile_photo = serializers.ImageField(write_only=True)

    categories = serializers.ListField(
        child=serializers.IntegerField(),
        write_only=True
    )

    class Meta:
        model = User
        fields = [
            'email', 'mobile_number', 'password',
            'full_name', 'state', 'city', 'pincode', 'profile_photo', 'categories'
        ]
        extra_kwargs = {'password': {'write_only': True}}

    def create(self, validated_data):
        full_name = validated_data.pop('full_name')
        state = validated_data.pop('state')
        city = validated_data.pop('city')
        pincode = validated_data.pop('pincode')
        profile_photo = validated_data.pop('profile_photo')
        category_ids = validated_data.pop('categories')

        user = User.objects.create_user(role='student', **validated_data)

        student_profile = StudentProfile.objects.create(
            user=user,
            full_name=full_name,
            state=state,
            city=city,
            pincode=pincode,
            profile_photo=profile_photo
        )

        categories = Category.objects.filter(id__in=category_ids)
        student_profile.categories.set(categories)

        return user



class TutorRegistrationSerializer(serializers.ModelSerializer):
    full_name = serializers.CharField(write_only=True)
    gender = serializers.CharField(write_only=True, required=False)
    state = serializers.CharField(write_only=True)    # new
    city = serializers.CharField(write_only=True)     # new
    pincode = serializers.CharField(write_only=True)  # new
    qualification = serializers.CharField(write_only=True)
    experience_years = serializers.IntegerField(write_only=True)
    hourly_rate = serializers.DecimalField(max_digits=6, decimal_places=2, write_only=True)
    description = serializers.CharField(write_only=True)
    available_days = serializers.CharField(write_only=True)
    profile_image = serializers.ImageField(write_only=True,required=False)
   
    categories = serializers.ListField(
        child=serializers.IntegerField(),
        write_only=True
    )

    class Meta:
        model = User
        fields = [
            'email', 'mobile_number', 'password',
            'full_name', 'gender', 'state', 'city', 'pincode',
            'qualification', 'experience_years', 'hourly_rate',
            'description', 'available_days', 'profile_image', 'categories'
        ]
        extra_kwargs = {'password': {'write_only': True}}

    def create(self, validated_data):
        full_name = validated_data.pop('full_name')
        gender = validated_data.pop('gender', '')
        state = validated_data.pop('state')
        city = validated_data.pop('city')
        pincode = validated_data.pop('pincode')
        qualification = validated_data.pop('qualification')
        experience_years = validated_data.pop('experience_years')
        hourly_rate = validated_data.pop('hourly_rate')
        description = validated_data.pop('description')
        available_days = validated_data.pop('available_days')
        profile_image = validated_data.pop('profile_image',None)
       
        category_ids = validated_data.pop('categories', [])

        category_instances = Category.objects.filter(id__in=category_ids)
        if len(category_instances) != len(category_ids):
            raise serializers.ValidationError("One or more category IDs are invalid.")

        user = User.objects.create_user(role='tutor', **validated_data)
        
        profile_data = {}
            
               
        if profile_image:
            profile_data['profile_image'] = profile_image

        tutor_profile = TutorProfile.objects.create(
            user=user,
            full_name=full_name,
            gender=gender,
            state=state,
            city=city,
            pincode=pincode,
            qualification=qualification,
            experience_years=experience_years,
            hourly_rate=hourly_rate,
            description=description,
            available_days=available_days,
         
            **profile_data
        )

        tutor_profile.categories.set(category_instances)

        return user
        



class LoginSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True)

    def validate(self, attrs):
        email = attrs.get('email')
        password = attrs.get('password')

        user = authenticate(email=email, password=password)
        if not user:
            raise serializers.ValidationError("Invalid credentials")

        if user.is_rejected:
            raise serializers.ValidationError(f"Account rejected: {user.rejection_reason or 'No reason provided'}")

        if not user.is_approved:
            raise serializers.ValidationError("Account not approved by admin yet")

        attrs['user'] = user
        return attrs

class ForgotPasswordSerializer(serializers.Serializer):
    email = serializers.EmailField()

    def validate_email(self, value):
        try:
            user = User.objects.get(email=value)
        except User.DoesNotExist:
            raise serializers.ValidationError("No account found with this email")
        self.context['user'] = user
        return value


class ResetPasswordSerializer(serializers.Serializer):
    token = serializers.CharField()
    new_password = serializers.CharField(write_only=True)

    def validate(self, attrs):
        token = attrs.get('token')
        try:
            user = User.objects.get(reset_password_token=token)
        except User.DoesNotExist:
            raise serializers.ValidationError("Invalid or expired token")
        self.context['user'] = user
        return attrs

    def save(self):
        user = self.context['user']
        user.set_password(self.validated_data['new_password'])
        user.clear_reset_token()
        user.save()
        return user

class StudentProfileSerializer(serializers.ModelSerializer):
    email = serializers.EmailField(source='user.email')
    mobile_number = serializers.CharField(source='user.mobile_number')
    is_approved = serializers.BooleanField(source='user.is_approved')
    is_rejected = serializers.BooleanField(source='user.is_rejected')
    role = serializers.CharField(source='user.role')
    categories = serializers.StringRelatedField(many=True)

    class Meta:
        model = StudentProfile
        fields = [
            'email', 'mobile_number', 'full_name',
            'state', 'city', 'pincode', 'categories',
            'is_approved', 'is_rejected', 'role'
        ]

class TutorProfileSerializer(serializers.ModelSerializer):
    email = serializers.EmailField(source='user.email')
    mobile_number = serializers.CharField(source='user.mobile_number')
    is_approved = serializers.BooleanField(source='user.is_approved')
    is_rejected = serializers.BooleanField(source='user.is_rejected')
    role = serializers.CharField(source='user.role')
    categories = serializers.StringRelatedField(many=True)

    class Meta:
        model = TutorProfile
        fields = [
            'email', 'mobile_number', 'full_name', 'gender',
            'state', 'city', 'pincode',
            'qualification', 'experience_years', 'hourly_rate',
            'description', 'available_days', 'categories',
            'is_approved', 'is_rejected', 'role'
        ]


class CategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = Category
        fields = ['id', 'name', 'parent']
        
class CategoryTreeSerializer(serializers.ModelSerializer):
    subcategories = serializers.SerializerMethodField()

    class Meta:
        model = Category
        fields = ['id', 'name', 'subcategories']

    def get_subcategories(self, obj):
        children = obj.subcategories.all()
        return CategoryTreeSerializer(children, many=True).data







 
