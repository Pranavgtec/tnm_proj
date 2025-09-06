from rest_framework import generics, status
from rest_framework.response import Response
from rest_framework.permissions import AllowAny, IsAdminUser,IsAuthenticated,IsAdminUser
from rest_framework.authtoken.models import Token
from .serializers import *
from core.models import User, StudentProfile, TutorProfile
from rest_framework.views import APIView
from rest_framework.parsers import MultiPartParser, FormParser
import pandas as pd
import pyotp
from django.core.cache import cache
from twilio.rest import Client
from  core.utils.otp import send_otp_via_2factor, verify_otp_via_2factor
from django.core.files.storage import default_storage
from django.core.files.base import ContentFile
import os



class StudentRegisterView(generics.CreateAPIView):
    serializer_class = StudentRegistrationSerializer
    permission_classes = [AllowAny]  

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        token, _ = Token.objects.get_or_create(user=user)
        return Response({
            "message": "Student registered successfully. Awaiting admin approval.",
            "token": token.key,
            "role": user.role,
            "is_approved": user.is_approved
        }, status=status.HTTP_201_CREATED)


def save_temp_image(image_file):
    temp_path = default_storage.save(f'temp/{image_file.name}', ContentFile(image_file.read()))
    return temp_path


class TutorRegisterView(generics.GenericAPIView):
    serializer_class = TutorRegistrationSerializer
    permission_classes = [AllowAny]

    def post(self, request, *args, **kwargs):
        # Checks if this is Step 2 (user has entered OTP and email).
        if 'otp' in request.data and 'email' in request.data:
            email = request.data.get('email')
            otp_input = request.data.get('otp')
            # Reads email and OTP from user input.

            session_id = cache.get(f'otp_session_{email}')
            if not session_id:
                return Response({"error": "OTP expired or not found."}, status=status.HTTP_400_BAD_REQUEST)

            result = verify_otp_via_2factor(session_id, otp_input)

            if result.get("Status") != "Success":
                return Response({"error": "Invalid OTP."}, status=status.HTTP_400_BAD_REQUEST)

            # OTP is valid — retrieve cached user data
            user_data = cache.get(f'pending_user_data_{email}')
            if not user_data:
                return Response({"error": "User data expired or not found."}, status=status.HTTP_400_BAD_REQUEST)

            # Handle image recovery
            temp_image_path = user_data.pop('temp_image_path', None)
            if temp_image_path and default_storage.exists(temp_image_path):
                with default_storage.open(temp_image_path, 'rb') as f:
                    file_data = f.read()
                user_data['profile_image'] = ContentFile(file_data, name=os.path.basename(temp_image_path))

            serializer = self.get_serializer(data=user_data)
            serializer.is_valid(raise_exception=True)
            user = serializer.save()

            # Clean up temp image and cache
            if temp_image_path and default_storage.exists(temp_image_path):
                default_storage.delete(temp_image_path)

            cache.delete(f'otp_session_{email}')
            cache.delete(f'pending_user_data_{email}')

            token, _ = Token.objects.get_or_create(user=user)

            return Response({
                "message": "Tutor registered successfully.",
                "token": token.key,
                "role": user.role,
                "is_approved": user.is_approved,
                "state": user.tutor_profile.state,
                "city": user.tutor_profile.city,
                "pincode": user.tutor_profile.pincode
            }, status=status.HTTP_201_CREATED)

        # Step 1: Send OTP
        else:
            serializer = self.get_serializer(data=request.data)
            serializer.is_valid(raise_exception=True)

            email = serializer.validated_data.get('email')
            mobile_number = serializer.validated_data.get('mobile_number')

            image_file = request.FILES.get('profile_image')
            temp_image_path = None

            if image_file:
                temp_image_path = save_temp_image(image_file)

            user_data = serializer.validated_data.copy()
            user_data.pop('profile_image', None)
            user_data['temp_image_path'] = temp_image_path

            cache.set(f'pending_user_data_{email}', user_data, timeout=300)

            try:
                session_id = send_otp_via_2factor(mobile_number)
                cache.set(f'otp_session_{email}', session_id, timeout=300)
            except Exception as e:
                return Response({"error": str(e)}, status=500)

            return Response({
                "message": "OTP sent to your phone number. Please verify."
            }, status=status.HTTP_200_OK)

class LoginView(generics.GenericAPIView):
    serializer_class = LoginSerializer
    permission_classes = [AllowAny]  

    def post(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.validated_data['user']

        #  Block unapproved users from logging in
        if not user.is_approved:
            return Response(
                {"detail": "Your account is awaiting admin approval."},
                status=status.HTTP_403_FORBIDDEN
            )

        token, _ = Token.objects.get_or_create(user=user)
        return Response({
            'token': token.key,
            'role': user.role,
            'is_approved': user.is_approved
        })


class ReviewUserView(generics.UpdateAPIView):
    queryset = User.objects.all()
    permission_classes = [IsAdminUser]
    lookup_field = 'pk'

    def update(self, request, *args, **kwargs):
        user = self.get_object()
        action = request.data.get('action', '').lower()

        if action == 'approve':
            user.is_approved = True
            user.is_rejected = False
            user.rejection_reason = ''
            msg = f"{user.email} approved successfully"

        elif action == 'reject':
            user.is_approved = False
            user.is_rejected = True
            user.rejection_reason = request.data.get('reason', 'No reason provided')
            msg = f"{user.email} rejected successfully"

        else:
            return Response({"error": "Invalid action. Use 'approve' or 'reject'."},
                            status=status.HTTP_400_BAD_REQUEST)

        user.save()
        return Response({
            "message": msg,
            "is_approved": user.is_approved,
            "is_rejected": user.is_rejected,
            "rejection_reason": user.rejection_reason
        })

class ForgotPasswordView(generics.GenericAPIView):
    serializer_class = ForgotPasswordSerializer
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.context['user']
        token = user.generate_reset_token()

       
        return Response({"message": "Password reset token generated", "reset_token": token})


class ResetPasswordView(generics.GenericAPIView):
    serializer_class = ResetPasswordSerializer
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response({"message": "Password has been reset successfully"})
    


class AdminStudentListView(generics.ListAPIView):
    queryset = StudentProfile.objects.select_related('user').all()
    serializer_class = StudentProfileSerializer
    permission_classes = [IsAdminUser]


class AdminTutorListView(generics.ListAPIView):
    queryset = TutorProfile.objects.select_related('user').all()
    serializer_class = TutorProfileSerializer
    permission_classes = [IsAdminUser]



class ApprovedStudentsListView(generics.ListAPIView):
    serializer_class = StudentProfileSerializer
    permission_classes = [IsAdminUser]

    def get_queryset(self):
        return StudentProfile.objects.select_related('user').filter(user__is_approved=True, user__is_rejected=False)


class RejectedStudentsListView(generics.ListAPIView):
    serializer_class = StudentProfileSerializer
    permission_classes = [IsAdminUser]

    def get_queryset(self):
        return StudentProfile.objects.select_related('user').filter(user__is_rejected=True)


class ApprovedTutorsListView(generics.ListAPIView):
    serializer_class = TutorProfileSerializer
    permission_classes = [IsAdminUser]

    def get_queryset(self):
        return TutorProfile.objects.select_related('user').filter(user__is_approved=True, user__is_rejected=False)


class RejectedTutorsListView(generics.ListAPIView):
    serializer_class = TutorProfileSerializer
    permission_classes = [IsAdminUser]

    def get_queryset(self):
        return TutorProfile.objects.select_related('user').filter(user__is_rejected=True)





class TutorDashboardStudentsView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        user = request.user

        # Check tutor role
        if user.role != 'tutor':
            return Response({"error": "Only tutors can access this endpoint"}, status=status.HTTP_403_FORBIDDEN)

        # Check approval
        if not user.is_approved:
            return Response({"error": "Your account is not approved yet"}, status=status.HTTP_403_FORBIDDEN)

        # ✅ Get all approved students
        students = StudentProfile.objects.filter(user__is_approved=True)

        serializer = StudentProfileSerializer(students, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)
    

class StudentDashboardTutorsView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        user = request.user

        # ✅ Check if student
        if user.role != 'student':
            return Response({"error": "Only students can access this endpoint"}, status=status.HTTP_403_FORBIDDEN)

        # ✅ Check if student is approved
        if not user.is_approved:
            return Response({"error": "Your account is not approved yet"}, status=status.HTTP_403_FORBIDDEN)

        # ✅ Fetch all approved tutors
        tutors = TutorProfile.objects.filter(user__is_approved=True)

        serializer = TutorProfileSerializer(tutors, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)


# # 🔹 Category Views
# class CategoryCreateView(generics.ListCreateAPIView):
#     queryset = Category.objects.filter(parent=None)
#     permission_classes = [IsAdminUser]
#     parser_classes = [MultiPartParser, FormParser]

#     def get_serializer_class(self):
#         if self.request.method == 'POST' and self.request.FILES.get('file'):
#             return None  # No serializer needed for file upload
#         if self.request.method == 'POST':
#             return CategorySerializer

#     def create(self, request, *args, **kwargs):
#         if request.FILES.get('file'):
#             return self._handle_bulk_upload(request)
#         return super().create(request, *args, **kwargs)

#     def _handle_bulk_upload(self, request):
#         file = request.FILES['file']
#         parent_id = request.data.get('parent_id')
#         created = []

#         try:
#             df = pd.read_excel(file, engine='openpyxl')

#             # ✅ Check for empty file or no columns
#             if df.empty or df.shape[1] == 0:
#                 return Response({"error": "Uploaded Excel file is empty or has no columns."}, status=400)

#             # ✅ Convert all column names to uppercase for uniformity
#             df.columns = [col.strip().upper() for col in df.columns]

#             # ✅ Case 1: Uploading top-level categories
#             if 'CATEGORY' in df.columns:
#                 if df.shape[1] != 1:
#                     return Response({"error": "Top-level category file must have only one column: 'CATEGORY'."}, status=400)

#                 for _, row in df.iterrows():
#                     raw_value = row.get('CATEGORY')
#                     if pd.isna(raw_value):
#                         continue

#                     name = str(raw_value).strip()
#                     if not name:
#                         continue

#                     # Check if category exists (case-insensitive)
#                     category = Category.objects.filter(name__iexact=name, parent=None).first()

#                     if not category:
#                         category = Category.objects.create(name=name, parent=None)
#                         created.append({
#                             "name": name,
#                             "parent": None
#                         })

#             # ✅ Case 2: Uploading subcategories under a parent
#             elif any(col.startswith('SUB') for col in df.columns):
#                 if not parent_id:
#                     return Response({"error": "Missing parent_id for subcategory upload."}, status=400)

#                 try:
#                     parent = Category.objects.get(id=parent_id)
#                 except Category.DoesNotExist:
#                     return Response({"error": "Invalid parent_id provided."}, status=400)

#                 for col in df.columns:
#                     if not col.startswith('SUB'):
#                         return Response({
#                             "error": f"Invalid column '{col}'. Only 'CATEGORY' or columns like 'SUB1', 'SUB2', etc. are allowed."
#                         }, status=400)

#                 for _, row in df.iterrows():
#                     parent_pointer = parent  # start from given parent
#                     for col in df.columns:
#                         raw_value = row.get(col)
#                         if pd.isna(raw_value):
#                             break

#                         name = str(raw_value).strip()
#                         if not name:
#                             break

#                         category = Category.objects.filter(name__iexact=name, parent=parent_pointer).first()

#                         if not category:
#                             category = Category.objects.create(name=name, parent=parent_pointer)
#                             created.append({
#                                 "name": name,
#                                 "parent": str(parent_pointer)
#                             })

#                         parent_pointer = category

#             else:
#                 return Response({
#                     "error": "Missing required column. Excel must contain either 'CATEGORY' or 'SUB1', 'SUB2', etc."
#                 }, status=400)

#             if not created:
#                 return Response({
#                     "error": "No categories created. Please check your Excel content."
#                 }, status=400)

#             return Response({
#                 "message": "Categories uploaded successfully.",
#                 "created": created
#             }, status=201)

#         except Exception as e:
#             return Response({"error": str(e)}, status=500)

class CategoryListView(generics.ListAPIView):
    queryset = Category.objects.filter(parent=None)
    serializer_class = CategoryTreeSerializer
    permission_classes = [AllowAny] 
        
class CategoryDeleteView(generics.DestroyAPIView):
    permission_classes = [IsAdminUser]
    queryset = Category.objects.all()

    def delete(self, request, *args, **kwargs):
        category = self.get_object()
        # Log full path before deletion
        full_path = str(category)

        # Optional: collect all descendants before deleting
        descendants = self.get_all_descendants(category)

        # Delete all descendants first (safe ordering)
        if descendants:
            Category.objects.filter(id__in=descendants).delete()

        # Delete the selected category
        category.delete()

        return Response(
            {"detail": f"Deleted category '{full_path}' and its {len(descendants)} subcategories."},
            status=status.HTTP_204_NO_CONTENT
        )

    def get_all_descendants(self, category):
        """
        Recursively find all descendant category IDs of the given category.
        """
        descendants = []

        def recurse(cat):
            for sub in cat.subcategories.all():
                descendants.append(sub.id)
                recurse(sub)

        recurse(category)
        return descendants
    
    
# 🔹 Category Views
class CategoryCreateView(generics.ListCreateAPIView):
    queryset = Category.objects.filter(parent=None)
    permission_classes = [IsAdminUser]
    parser_classes = [MultiPartParser, FormParser]

    def get_serializer_class(self):
        if self.request.method == 'POST' and self.request.FILES.get('file'):
            return None  # No serializer used during file upload
        if self.request.method == 'POST':
            return CategorySerializer
        return super().get_serializer_class()

    def create(self, request, *args, **kwargs):
        if request.FILES.get('file'):
            return self._handle_bulk_upload(request)
        return super().create(request, *args, **kwargs)

    def _handle_bulk_upload(self, request):
        file = request.FILES['file']
        parent_id = request.data.get('parent_id')

        try:
            df = pd.read_excel(file, engine='openpyxl')

            if df.empty:
                return Response({"error": "Uploaded Excel file is empty."}, status=400)
            
            
            # ✅ Forward-fill only up to the second-last column (not the last one)
            if len(df.columns) > 1:
                df[df.columns[:-1]] = df[df.columns[:-1]].ffill()
            else:
                df = df.ffill()

            # Get parent category if parent_id provided
            parent = None
            if parent_id:
                try:
                    parent = Category.objects.get(id=parent_id)
                except Category.DoesNotExist:
                    return Response({"error": "Invalid parent_id provided."}, status=400)

            created = []
            if len(df.columns) > 1:
                created = self._handle_nested_categories(df)
            else:
                created = self._handle_flat_categories(df, parent)

            if not created:
                return Response({"error": "No new categories created."}, status=400)

            return Response({
                "message": "Categories uploaded successfully.",
                "created": created
            }, status=201)

        except Exception as e:
            return Response({"error": str(e)}, status=500)

    def _handle_nested_categories(self, df):
        """
        Create nested categories from multi-column Excel.
        Each column represents one level.
        """
        created = []

        for _, row in df.iterrows():
            parent = None
            for col in df.columns:
                value = row.get(col)

                # ✅ Skip if this cell is blank (don’t mistakenly reuse ffill in last column)
                if pd.isna(value) or str(value).strip() == "":
                    break

                name = str(value).strip()

                category, created_flag = Category.objects.get_or_create(
                    name=name,
                    parent=parent
                )

                if created_flag:
                    created.append({
                        "name": name,
                        "parent": str(parent) if parent else None
                    })

                # Move down one level
                parent = category

        return created

    def _handle_flat_categories(self, df, parent):
        """
        Create categories from a single-column Excel,
        all categories will share the same parent (or None).
        """
        created = []
        col = df.columns[0]

        for _, row in df.iterrows():
            name = str(row.get(col)).strip()
            if not name:
                continue

            category, created_flag = Category.objects.get_or_create(
                name=name,
                parent=parent
            )

            if created_flag:
                created.append({
                    "name": name,
                    "parent": str(parent) if parent else None
                })

        return created